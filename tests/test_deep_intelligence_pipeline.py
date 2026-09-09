from __future__ import annotations

import hashlib
import json
import sqlite3
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import getinfo.intelligence.research_expansion as research_expansion_module
from getinfo.collectors.common import ensure_runtime_source, insert_event_entity, insert_raw_normalized_event
from getinfo.collectors.official_pipeline import collect_official_plan_events
from getinfo.collectors.papers import _topic_ids_for_paper
from getinfo.collectors.source_coverage import collect_source_coverage
from getinfo.intelligence.daily_heavy import (
    _analysis_run_id,
    _analysis_quality,
    _ai_lane_payload as _daily_ai_lane_payload,
    _daily_context_pack,
    _daily_lane_contract,
    _daily_lane_evidence_pack,
    _daily_lane_task,
    _has_auditable_measured_research_outcome,
    _join_text_values,
    _lane_payload,
    _merge_record_insight,
    _normalized_falsifiable_forecasts,
    _paper_reproduction_hints_from_chunks,
    _persist_generated_exploration_backlog,
    _quality_blocker_partition,
    _quality_gap_tasks,
    _record_batch_candidates,
    _record_domain_profile,
    _record_insight_contract,
    _record_insights,
    _record_next_build_tasks,
    _record_source_chunks_for_ai,
    _refine_record_insights_with_ai,
    _run_topic_expert_lens_depth,
    _source_document_reading,
    _select_topics,
    _topic_context,
    _validated_topic_exploration_history,
    run_daily_heavy_analysis,
)
from getinfo.intelligence.agent_quality_loop import build_agent_shared_context
from getinfo.intelligence.document_grounding import backfill_publication_fulltexts, ensure_source_documents
from getinfo.intelligence.research_expansion import (
    _accepted_prior_output_digest,
    _ai_lane_payload as _expansion_ai_lane_payload,
    _classify_lane_payload as _classify_expansion_lane_payload,
    _context_with_referenced_source_documents,
    _evidence_catalog,
    _lane_contract as _expansion_lane_contract,
    _normalize_exploration_task_contract,
    _repair_synthesis_citation_bindings,
    _synthesis_grounding_blockers,
    run_research_expansion,
)
from getinfo.intelligence.research_invention import (
    _ai_lane_payload as _invention_ai_lane_payload,
    _lane_contract as _invention_lane_contract,
    run_research_invention,
)
from getinfo.intelligence.topics import (
    assign_topics_and_backfill,
    infer_topic_ids,
    refine_topic_ids,
    select_active_topics_by_ids,
)
from getinfo.experiments.request_compiler import prepare_strict_experiment_requests
from getinfo.pipeline.contract_runner import run_contract
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.ranker import score_candidates
from getinfo.reporting.family import build_report_family
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "deep.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def test_paper_reproduction_hints_do_not_invent_an_unspecified_baseline() -> None:
    hints = _paper_reproduction_hints_from_chunks(
        [
            {
                "chunk_text": (
                    "We introduce a scientific workflow for generating hypotheses and planning experiments. "
                    "The available excerpt does not describe the evaluation setup or comparison systems."
                )
            }
        ]
    )

    baseline = " ".join(hints["baselines"])
    assert "reproduce the simplest baseline" not in baseline
    assert "not identified" in baseline
    assert "Experimental Setup" in baseline


def _accepted_live_daily_lane(**kwargs: Any) -> dict[str, Any]:
    payload = {
        **dict(kwargs.get("fallback") or {}),
        "_ai": {
            "status": "pass",
            "provider": "fixture",
            "model": "fixture-high",
        },
        "_quality": {
            "status": "pass",
            "semantic_status": "pass",
            "semantic_score": 0.94,
        },
    }
    if kwargs.get("agent_id") == "synthesis_forecast_agent":
        evidence_pack = kwargs.get("evidence_pack") or {}
        evidence_ids = [
            evidence_id
            for chunk in evidence_pack.get("document_chunks", [])
            for evidence_id in chunk.get("evidence_ids", [])
        ]
        if not evidence_ids:
            evidence_ids = [
                str(signal.get("normalized_event_id") or "")
                for signal in evidence_pack.get("signals", [])
                if str(signal.get("normalized_event_id") or "").strip()
            ]
        payload["forecasts"] = [
            {
                "forecast_text": "A second independent implementation will publish a comparable verifier result.",
                "horizon": "30-90d",
                "trigger_conditions": ["two independently published result bundles"],
                "disconfirming_conditions": ["no gain over the frozen baseline under the same workload"],
                "evidence_ids": evidence_ids[:1],
                "uncertainty": "medium",
                "confidence": 0.68,
            }
        ]
    return payload


def test_expert_lens_loop_history_uses_only_validated_positive_gain_exploration(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        validated_receipt = {
            "status": "completed_validated",
            "completed_task_count": 1,
            "synthesis_evidence_gain": {
                "scalar": 7,
                "new_supported_claim_ids": ["claim_grounded_loop"],
            },
            "synthesis_receipt": {
                "receipt_id": "receipt_synthesis_grounded_loop",
                "status": "completed",
                "evidence_ids": ["evidence_grounded_loop"],
                "provider": "cpa_chatgpt",
                "model": "gpt-5.6-sol",
            },
        }
        rows = [
            (
                "exploration_validated",
                "golden_loop_run",
                "task_validated",
                "topic_loop_history",
                "completed",
                "multi_round_provider_router",
                "raw_grounded_loop",
                "norm_grounded_loop",
                {"investigation_receipt": validated_receipt},
            ),
            (
                "exploration_completed_with_gaps",
                "golden_loop_run",
                "task_completed_with_gaps",
                "topic_loop_history",
                "completed",
                "multi_round_provider_router",
                "raw_completed_with_gaps",
                "norm_completed_with_gaps",
                {
                    "investigation_receipt": {
                        **validated_receipt,
                        "status": "completed_with_gaps",
                        "synthesis_evidence_gain": {
                            "scalar": 3,
                            "new_supported_claim_ids": ["claim_completed_with_gaps"],
                        },
                        "synthesis_receipt": {
                            **validated_receipt["synthesis_receipt"],
                            "receipt_id": "receipt_completed_with_gaps",
                            "evidence_ids": ["evidence_completed_with_gaps"],
                        },
                    }
                },
            ),
            (
                "exploration_blocked",
                "golden_loop_run",
                "task_blocked",
                "topic_loop_history",
                "blocked",
                "multi_round_provider_router",
                "raw_blocked",
                "norm_blocked",
                {"investigation_receipt": {**validated_receipt, "status": "blocked"}},
            ),
        ]
        for (
            exploration_id,
            run_id,
            task_id,
            topic_id,
            status,
            source_mode,
            raw_event_id,
            normalized_event_id,
            raw,
        ) in rows:
            conn.execute(
                """
                INSERT INTO exploration_runs
                  (id, run_id, task_id, topic_id, status, source_mode,
                   result_raw_event_id, result_normalized_event_id,
                   started_at, finished_at, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exploration_id,
                    run_id,
                    task_id,
                    topic_id,
                    status,
                    source_mode,
                    raw_event_id,
                    normalized_event_id,
                    utc_now(),
                    utc_now(),
                    json.dumps(raw, ensure_ascii=False, sort_keys=True),
                ),
            )
        conn.commit()

        history = _validated_topic_exploration_history(
            conn,
            run_id="golden_loop_run",
            topic_id="topic_loop_history",
        )

    assert len(history) == 1
    by_iteration = {item["iteration_id"]: item for item in history}
    item = by_iteration["exploration_validated"]
    assert item["iteration_id"] == "exploration_validated"
    assert item["completed_tasks"] == ["task_validated"]
    assert item["score_delta"] == 7.0
    assert set(item["new_evidence_ids"]) >= {
        "evidence_grounded_loop",
        "claim_grounded_loop",
        "raw_grounded_loop",
        "norm_grounded_loop",
    }
    assert item["receipts"][0]["status"] == "validated"
    assert "exploration_completed_with_gaps" not in by_iteration
    assert "exploration_blocked" not in by_iteration


def test_topic_expert_lens_depth_receives_validated_exploration_history(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_depth_loop(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "status": "pass",
            "iteration_id": "depth_iteration_fixture",
            "overall_score": 10.0,
            "average_score": 10.0,
            "state_path": "",
            "evaluation_path": "",
            "loop_history": kwargs.get("initial_loop_history") or [],
        }

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop",
        fake_depth_loop,
    )
    with _conn(tmp_path) as conn:
        receipt = {
            "status": "completed_validated",
            "completed_task_count": 1,
            "synthesis_evidence_gain": {
                "scalar": 4,
                "new_supported_claim_ids": ["claim_depth_context"],
            },
            "synthesis_receipt": {
                "receipt_id": "receipt_depth_context",
                "status": "completed",
                "evidence_ids": ["evidence_depth_context"],
                "provider": "cpa_chatgpt",
                "model": "gpt-5.6-sol",
            },
        }
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode,
               result_raw_event_id, result_normalized_event_id,
               started_at, finished_at, raw_json)
            VALUES (?, ?, ?, ?, 'completed', 'multi_round_provider_router',
                    ?, ?, ?, ?, ?)
            """,
            (
                "exploration_depth_context",
                "daily_depth_context",
                "task_depth_context",
                "topic_depth_context",
                "raw_depth_context",
                "norm_depth_context",
                utc_now(),
                utc_now(),
                json.dumps({"investigation_receipt": receipt}, sort_keys=True),
            ),
        )
        conn.commit()

        result = _run_topic_expert_lens_depth(
            conn=conn,
            topic={"id": "topic_depth_context", "title": "Depth context"},
            context={"source_documents": []},
            artifact_dir=tmp_path,
            run_id="daily_depth_context",
            ai_mode="dynamic",
        )

    assert result["status"] == "pass"
    history = captured["initial_loop_history"]
    assert len(history) == 1
    assert history[0]["iteration_id"] == "exploration_depth_context"
    assert history[0]["score_delta"] == 4.0


def test_daily_context_pack_binds_chunks_to_exact_evidence_ids() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "ne_public",
                "title": "Public signal",
                "url": "https://example.com/public",
            }
        ],
        "timeline": [],
        "publications": [],
        "edges": [],
        "analysis_evidence_ids": [f"global_{index}" for index in range(100)],
        "analysis_evidence_index": {
            "by_chunk": {
                "chunk_public": ["evidence_public_chunk"],
                "chunk_private": ["evidence_private_chunk"],
            },
            "by_document": {
                "doc_public": ["evidence_public_document"],
                "doc_private": ["evidence_private_document"],
            },
        },
        "analysis_phase": "post_experiment",
        "research_actions": {
            "counts": {"completed": 1},
            "completed_actions": [{"action_id": "action_verified"}],
        },
        "experiment_results": {
            "counts": {"total": 1, "passed": 1},
            "records": [{"experiment_run_id": "experiment_verified"}],
        },
        "research_expansion": {
            "latent_connections": [{"claim": "A retrieved cross-source mechanism"}],
        },
        "research_invention": {
            "research_problem_reframe": {"question": "Which intervention changes the outcome?"},
            "invention_hypotheses": [{"id": "hypothesis_verified", "claim": "A testable claim"}],
        },
        "source_documents": [
            {
                "document_id": "doc_public",
                "chunk_id": "chunk_public",
                "normalized_event_id": "ne_public",
                "title": "Public source",
                "source_url": "https://example.com/public",
                "chunk_index": 0,
                "chunk_text": "public evidence body",
                "privacy_scope": "public",
            },
            {
                "document_id": "doc_private",
                "chunk_id": "chunk_private",
                "normalized_event_id": "ne_private",
                "title": "Private source",
                "source_url": "https://example.com/private",
                "chunk_index": 0,
                "chunk_text": "private evidence body",
                "privacy_scope": "private_personalized",
            },
        ],
    }

    pack = _daily_context_pack(
        {"id": "topic_context_binding", "title": "Context binding"},
        context,
    )

    assert pack["document_chunks"][0]["evidence_ids"] == ["evidence_public_chunk"]
    assert pack["document_chunks"][1]["evidence_ids"] == ["evidence_private_chunk"]
    assert pack["analysis_phase"] == "post_experiment"
    assert pack["research_actions"]["completed_actions"][0]["action_id"] == "action_verified"
    assert pack["experiment_results"]["records"][0]["experiment_run_id"] == "experiment_verified"
    assert pack["research_expansion"]["latent_connections"][0]["claim"].startswith("A retrieved")
    assert pack["research_invention"]["invention_hypotheses"][0]["id"] == "hypothesis_verified"
    assert "global_99" not in json.dumps(pack, ensure_ascii=False)


def test_analysis_quality_normalizes_structured_skeptical_blockers() -> None:
    context = {
        "signals": [{"url": "https://example.com/evidence", "layer": "fact"}],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [],
        "edges": [],
    }
    lanes = {
        "skeptical_qa_agent": {
            "blockers": [
                {
                    "code": "official_performance_measurements_absent",
                    "status": "blocking",
                    "basis": "No official result table is present.",
                    "evidence_ids": ["evidence_1"],
                },
                "no_candidate_report",
            ]
        },
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the verifier"],
        },
        "synthesis_forecast_agent": {"forecast_seed": {"trigger": "result bundle published"}},
    }

    quality = _analysis_quality(context, lanes)

    assert quality["status"] == "backlog"
    assert all(isinstance(item, str) for item in quality["blockers"])
    assert "no_candidate_report" in quality["blockers"]
    assert "official_performance_measurements_absent" in quality["blockers"]


def test_analysis_quality_preserves_claim_local_restrictions_without_blocking_artifact() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": f"evidence_{index}",
                "url": f"https://example.com/evidence/{index}",
                "layer": "fact",
                "source_type": source_type,
            }
            for index, source_type in enumerate(("paper", "official", "github"), start=1)
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
    }
    lanes = {
        "skeptical_qa_agent": {
            "blockers": [
                {
                    "id": "B2",
                    "status": "active_claim_local",
                    "issue": "A performance claim lacks direct result artifacts.",
                    "blocked_claims": ["U1"],
                    "evidence_ids": ["evidence_1"],
                }
            ]
        },
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the verifier"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "Independent implementations will publish comparable verifier results.",
                    "horizon": "30-90d",
                    "trigger_conditions": ["two independent result bundles"],
                    "disconfirming_conditions": ["no reproducible gain over the frozen baseline"],
                    "evidence_ids": ["evidence_1"],
                    "uncertainty": "medium",
                    "confidence": 0.7,
                }
            ]
        },
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention={
            "invention_hypotheses": [{"claim": f"H{index}"} for index in range(3)],
            "experiment_blueprints": [
                {"evaluation_metric": f"metric_{index}"} for index in range(2)
            ],
            "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
            "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
            "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
        },
        analysis_phase="pre_experiment",
    )

    assert quality["status"] == "pass"
    assert quality["blockers"] == []
    assert quality["claim_restrictions"] == [
        {
            "id": "B2",
            "status": "active_claim_local",
            "issue": "A performance claim lacks direct result artifacts.",
            "blocked_claims": ["U1"],
            "evidence_ids": ["evidence_1"],
        }
    ]


def test_analysis_quality_defers_only_pre_experiment_epistemic_limits() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": f"evidence_{index}",
                "url": f"https://example.com/evidence/{index}",
                "layer": "fact",
                "source_type": source_type,
            }
            for index, source_type in enumerate(("paper", "official", "github"), start=1)
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
    }
    epistemic_limits = [
        "completeness_limited_by_selection",
        "external_url_requirement_not_met_by_internal_receipts",
        "generalization_not_established",
        "quantitative_efficacy_not_established",
        "experiment_results_not_available",
        "research_actions_not_executed",
    ]
    lanes = {
        "skeptical_qa_agent": {"blockers": epistemic_limits},
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the verifier"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "The governed intervention will improve a frozen metric.",
                    "horizon": "30d",
                    "trigger_conditions": ["a complete result bundle"],
                    "disconfirming_conditions": ["no gain over the frozen parent"],
                    "evidence_ids": ["evidence_1"],
                    "uncertainty": "high",
                    "confidence": 0.6,
                }
            ]
        },
    }
    invention = {
        "invention_hypotheses": [{"claim": f"H{index}"} for index in range(3)],
        "experiment_blueprints": [
            {
                "evaluation_metric": f"metric_{index}",
                "falsification_criteria": f"falsifier_{index}",
            }
            for index in range(3)
        ],
        "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
        "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
        "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
    }

    planning_quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="pre_experiment",
    )
    final_quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="post_experiment",
    )

    assert planning_quality["status"] == "pass"
    assert planning_quality["blockers"] == []
    assert {item["code"] for item in planning_quality["claim_restrictions"]} == set(
        epistemic_limits
    )
    assert all(
        item["resolution_stage"] == "post_experiment"
        for item in planning_quality["claim_restrictions"]
    )
    assert final_quality["status"] == "backlog"
    assert set(final_quality["blockers"]) == {
        *epistemic_limits,
        "missing_topic_bound_experiment_closure",
    }


def test_post_experiment_quality_keeps_scoped_limits_as_claim_restrictions() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "evidence_commentary",
                "url": "https://example.com/commentary",
                "layer": "commentary",
                "source_type": "personal_blog",
            }
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
        "research_actions": {
            "counts": {"completed": 1, "delegated": 0, "active": 0, "blocked": 0},
            "completed_actions": [{"action_id": "action_1", "artifact_paths": ["result.json"]}],
        },
        "experiment_results": {
            "counts": {"total": 1, "passed": 1},
            "records": [
                {
                    "experiment_run_id": "experiment_1",
                    "run_id": "run_1",
                    "topic_id": "topic_1",
                    "measurement_class": "research_outcome",
                    "run_status": "executed_passed",
                    "evaluation_status": "passed",
                    "decision_status": "proposal",
                    "proposal_uri": "/private/results/experiment_1.json",
                    "evidence_ids": ["evidence_commentary"],
                }
            ],
        },
    }
    lanes = {
        "skeptical_qa_agent": {
            "blockers": [
                {
                    "code": "completeness_limited_by_selection",
                    "scope": "artifact_wide",
                    "status": "active_artifact_blocker",
                    "issue": "The bounded context does not establish exhaustive coverage.",
                    "evidence_ids": ["evidence_commentary"],
                    "resolution_stage": "ongoing_monitoring",
                },
                {
                    "code": "external_url_requirement_not_met_by_internal_receipts",
                    "scope": "artifact_wide",
                    "status": "active_artifact_blocker",
                    "issue": "The immutable result receipt is private rather than publicly hosted.",
                    "evidence_ids": ["evidence_commentary"],
                    "resolution_stage": "publication",
                },
                {
                    "code": "no_public_fact_evidence",
                    "scope": "artifact_wide",
                    "status": "active_artifact_blocker",
                    "issue": "The source can support commentary and hypotheses, not public facts.",
                    "evidence_ids": ["evidence_commentary"],
                    "resolution_stage": "source_backfill",
                },
            ]
        },
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the bounded validation"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "The bounded intervention will improve the frozen metric.",
                    "horizon": "30d",
                    "trigger_conditions": ["a second receipt reproduces the gain"],
                    "disconfirming_conditions": ["the frozen metric does not improve"],
                    "evidence_ids": ["evidence_commentary"],
                    "uncertainty": "high",
                    "confidence": 0.55,
                }
            ]
        },
    }
    invention = {
        "invention_hypotheses": [{"id": f"H{index}", "claim": f"Claim {index}"} for index in range(3)],
        "experiment_blueprints": [
            {
                "evaluation_metric": f"metric_{index}",
                "falsification_criteria": f"falsifier_{index}",
            }
            for index in range(3)
        ],
        "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
        "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
        "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="post_experiment",
    )

    assert quality["status"] == "pass"
    assert quality["blockers"] == []
    assert {item["code"] for item in quality["claim_restrictions"]} == {
        "completeness_limited_by_selection",
        "external_url_requirement_not_met_by_internal_receipts",
        "no_public_fact_evidence",
    }
    assert all(item["scope"] == "claim_local" for item in quality["claim_restrictions"])


def test_post_experiment_quality_requires_deterministic_experiment_closure() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": f"evidence_{index}",
                "url": f"https://example.com/evidence/{index}",
                "layer": "fact",
                "source_type": source_type,
            }
            for index, source_type in enumerate(("paper", "official", "github"), start=1)
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
        "research_actions": {
            "counts": {"completed": 1, "delegated": 0, "active": 0, "blocked": 0},
            "completed_actions": [
                {
                    "action_id": "action_1",
                    "evidence_ids": ["evidence_1"],
                    "artifact_paths": ["/private/action-1.json"],
                }
            ],
        },
        "experiment_results": {"counts": {"total": 0}, "records": []},
    }
    lanes = {
        "skeptical_qa_agent": {"blockers": []},
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the bounded validation"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "The bounded intervention will improve the frozen metric.",
                    "horizon": "30d",
                    "trigger_conditions": ["a second receipt reproduces the gain"],
                    "disconfirming_conditions": ["the metric does not improve"],
                    "evidence_ids": ["evidence_1"],
                    "uncertainty": "high",
                    "confidence": 0.55,
                }
            ]
        },
    }
    invention = {
        "invention_hypotheses": [{"claim": f"H{index}"} for index in range(3)],
        "experiment_blueprints": [
            {
                "evaluation_metric": f"metric_{index}",
                "falsification_criteria": f"falsifier_{index}",
            }
            for index in range(3)
        ],
        "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
        "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
        "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="post_experiment",
    )

    assert quality["status"] == "backlog"
    assert "missing_topic_bound_experiment_closure" in quality["blockers"]


def test_post_experiment_quality_accepts_auditable_falsified_research_outcome() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": f"evidence_{index}",
                "url": f"https://example.com/evidence/{index}",
                "layer": "fact",
                "source_type": source_type,
            }
            for index, source_type in enumerate(("paper", "official", "github"), start=1)
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
        "research_actions": {
            "counts": {"completed": 1, "delegated": 0, "active": 0, "blocked": 0},
            "completed_actions": [
                {
                    "action_id": "action_1",
                    "evidence_ids": ["evidence_1"],
                    "artifact_paths": ["/private/action-1.json"],
                }
            ],
        },
        "experiment_results": {
            "counts": {"total": 1, "research_outcome": 1, "failed_or_blocked": 1},
            "records": [
                {
                    "experiment_run_id": "hotpotqa_react_falsified",
                    "run_id": "run_1",
                    "topic_id": "topic_1",
                    "measurement_class": "research_outcome",
                    "run_status": "executed_failed",
                    "evaluation_status": "failed",
                    "metric": {
                        "metric_name": "answer_f1",
                        "baseline_score": 0.8241909756909758,
                        "candidate_score": 0.6409802890607844,
                        "delta": -0.18321068663019127,
                        "passed_threshold": False,
                    },
                    "decision_type": "revert_recommended",
                    "decision_status": "recorded",
                    "artifact_uri": "/private/results/hotpotqa-result.json",
                    "evidence_ids": ["evidence_1"],
                }
            ],
        },
    }
    lanes = {
        "skeptical_qa_agent": {"blockers": []},
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the bounded validation"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "A narrower ReAct policy will recover the direct-answer gap.",
                    "horizon": "30d",
                    "trigger_conditions": ["a frozen rerun improves answer F1"],
                    "disconfirming_conditions": ["the paired interval remains below zero"],
                    "evidence_ids": ["evidence_1"],
                    "uncertainty": "high",
                    "confidence": 0.55,
                }
            ]
        },
    }
    invention = {
        "invention_hypotheses": [{"claim": f"H{index}"} for index in range(3)],
        "experiment_blueprints": [
            {
                "evaluation_metric": f"metric_{index}",
                "falsification_criteria": f"falsifier_{index}",
            }
            for index in range(3)
        ],
        "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
        "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
        "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="post_experiment",
    )

    assert quality["status"] == "pass"
    assert "missing_topic_bound_experiment_closure" not in quality["blockers"]


def test_post_experiment_quality_rejects_failed_run_without_measured_metrics() -> None:
    context = {
        "experiment_results": {
            "records": [
                {
                    "experiment_run_id": "crashed_run",
                    "run_id": "run_1",
                    "topic_id": "topic_1",
                    "measurement_class": "research_outcome",
                    "run_status": "executed_failed",
                    "evaluation_status": "failed",
                    "metric": {},
                    "decision_type": "revert_recommended",
                    "artifact_uri": "/private/results/crash.log",
                    "evidence_ids": ["evidence_1"],
                }
            ]
        }
    }

    assert _has_auditable_measured_research_outcome(context) is False


def test_analysis_run_identity_is_phase_bound() -> None:
    assert _analysis_run_id("same-production-run", "pre_experiment") != _analysis_run_id(
        "same-production-run",
        "post_experiment",
    )


@pytest.mark.parametrize(
    "runner",
    (
        run_research_expansion,
        run_research_invention,
        run_daily_heavy_analysis,
    ),
)
def test_research_lanes_block_explicit_empty_topic_scope(
    tmp_path: Path,
    runner,
) -> None:
    with _conn(tmp_path) as conn:
        result = runner(
            conn,
            run_id="explicit-empty-topic-scope",
            artifact_dir=tmp_path,
            topic_ids=(),
        )

    assert result["status"] == "blocked_missing_topic_scope"
    assert result["topic_count"] == 0
    assert result["selected_topic_ids"] == []


def test_post_experiment_quality_accepts_auditable_blocked_domain_closure() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": f"evidence_{index}",
                "url": f"https://example.com/evidence/{index}",
                "layer": "fact",
                "source_type": source_type,
            }
            for index, source_type in enumerate(("paper", "official", "github"), start=1)
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
        "research_actions": {
            "counts": {"completed": 0, "delegated": 0, "active": 0, "blocked": 1},
            "completed_actions": [],
            "delegated_actions": [],
            "active_actions": [],
            "blocked_actions": [
                {
                    "action_id": "action_blocked_1",
                    "evidence_ids": ["evidence_1"],
                    "blockers": ["official implementation artifact unavailable"],
                }
            ],
        },
        "experiment_results": {
            "counts": {
                "total": 1,
                "research_outcome": 0,
                "implementation_validation": 0,
                "blueprint_validation": 1,
                "passed": 0,
                "failed_or_blocked": 1,
                "decided": 0,
            },
            "records": [
                {
                    "experiment_run_id": "domain_compile_validation_1",
                    "topic_id": "topic_1",
                    "measurement_class": "blueprint_validation",
                    "run_status": "blocked",
                    "evaluation_status": "not_evaluated",
                    "artifact_uri": "/private/domain-validation.json",
                    "evidence_ids": ["evidence_1"],
                }
            ],
        },
    }
    lanes = {
        "skeptical_qa_agent": {
            "blockers": [
                {
                    "code": "experiment_results_not_available",
                    "scope": "artifact_wide",
                    "status": "active_artifact_blocker",
                    "issue": "No measured domain result exists because the official fixture is unavailable.",
                    "evidence_ids": ["evidence_1"],
                },
                {
                    "code": "research_actions_not_executed",
                    "scope": "artifact_wide",
                    "status": "active_artifact_blocker",
                    "issue": "The source-expansion action closed with an evidence-backed blocker.",
                    "evidence_ids": ["evidence_1"],
                },
            ]
        },
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["recover the official fixture before execution"],
        },
        "synthesis_forecast_agent": {
            "forecasts": [
                {
                    "forecast_text": "An official fixture will make the domain test executable.",
                    "horizon": "30d",
                    "trigger_conditions": ["an authenticated source fixture appears"],
                    "disconfirming_conditions": ["the authors confirm no artifact will be released"],
                    "evidence_ids": ["evidence_1"],
                    "uncertainty": "high",
                    "confidence": 0.55,
                }
            ]
        },
    }
    invention = {
        "invention_hypotheses": [{"id": f"H{index}", "claim": f"Claim {index}"} for index in range(3)],
        "experiment_blueprints": [
            {
                "evaluation_metric": f"metric_{index}",
                "falsification_criteria": f"falsifier_{index}",
            }
            for index in range(3)
        ],
        "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
        "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
        "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention=invention,
        analysis_phase="post_experiment",
    )

    assert quality["status"] == "pass"
    assert quality["blockers"] == []
    assert {item["code"] for item in quality["claim_restrictions"]} == {
        "experiment_results_not_available",
        "research_actions_not_executed",
    }


def test_quality_blocker_partition_canonicalizes_verbose_critic_limits() -> None:
    blockers, restrictions = _quality_blocker_partition(
        [
            "COMPLETENESS: Unresolved. The inventory selected 40 items and omitted 212.",
            "EXTERNAL-RESULT-URL: Unresolved. No result URL or immutable run output was supplied.",
            "GENERALIZATION: Unresolved. There are no held-out tasks or repeated seeds.",
            "QUANTITATIVE-EFFICACY: Unresolved. No baseline, metric, sample size, or effect estimate was supplied.",
            "EXPERIMENT EXECUTION: Unresolved. experiment_results reports total=0.",
            "RESEARCH-ACTION RECEIPTS: Unresolved. research_actions reports zero active or completed actions.",
        ]
    )

    assert restrictions == []
    assert set(blockers) == {
        "completeness_limited_by_selection",
        "external_url_requirement_not_met_by_internal_receipts",
        "generalization_not_established",
        "quantitative_efficacy_not_established",
        "experiment_results_not_available",
        "research_actions_not_executed",
    }


def test_daily_forecast_contract_requires_falsifier_and_evidence_binding() -> None:
    contract = _daily_lane_contract("synthesis_forecast_agent")

    forecast = contract["forecasts"][0]
    assert {
        "forecast_text",
        "horizon",
        "trigger_conditions",
        "disconfirming_conditions",
        "evidence_ids",
        "uncertainty",
        "confidence",
    } <= set(forecast)


def test_skeptical_qa_task_binds_inventory_and_forbids_evaluator_metadata() -> None:
    task = _daily_lane_task("skeptical_qa_agent", "pre_experiment")

    assert "evidence_inventory.selected_count" in task
    assert "evidence_inventory.total_count" in task
    assert "primary-context chunk count" in task
    assert "Never emit semantic_score_below_threshold" in task
    assert "research_actions and experiment_results" in task


def test_analysis_quality_blocks_legacy_watch_only_forecast() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "evidence_1",
                "url": "https://example.com/evidence",
                "layer": "fact",
                "source_type": "official",
            }
        ],
        "source_documents": [{"document_id": "doc_1"}],
        "publications": [{"id": "paper_1"}],
        "edges": [{"id": f"edge_{index}"} for index in range(4)],
    }
    lanes = {
        "skeptical_qa_agent": {"blockers": []},
        "teaching_agent": {
            "summary": "Mechanism explanation",
            "learning_prerequisites": ["baseline semantics"],
            "implementation_steps": ["run the verifier"],
        },
        "synthesis_forecast_agent": {
            "forecast_seed": {
                "watch": ["a future result"],
                "trigger": "result bundle published",
            }
        },
    }

    quality = _analysis_quality(
        context,
        lanes,
        expansion={"latent_connections": [{"claim": "cross-source mechanism"}]},
        invention={
            "invention_hypotheses": [{"claim": f"H{index}"} for index in range(3)],
            "experiment_blueprints": [
                {
                    "evaluation_metric": f"metric_{index}",
                    "falsification_criteria": "No gain over the baseline.",
                }
                for index in range(2)
            ],
            "method_transfer_candidates": [{"target": f"T{index}"} for index in range(3)],
            "failure_modes": [{"mode": f"F{index}"} for index in range(2)],
            "personal_research_fit": {"why_it_matters_for_user": "Runnable research path"},
        },
    )

    assert quality["status"] == "backlog"
    assert quality["scores"]["forecast_specificity"] == 0.0
    assert "missing_falsifiable_forecast" in quality["blockers"]


def test_deterministic_synthesis_fallback_emits_grounded_falsifiable_forecast() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "evidence_1",
                "title": "A bounded research signal",
                "url": "https://example.com/evidence",
                "layer": "fact",
                "source_type": "official",
                "privacy_level": "public",
            }
        ],
        "source_documents": [],
        "publications": [],
        "edges": [],
        "timeline": [],
    }

    payload = _lane_payload(
        {"id": "topic_bounded_signal", "title": "Bounded signal"},
        context,
        "synthesis_forecast_agent",
    )

    forecasts = _normalized_falsifiable_forecasts(
        payload,
        known_evidence_ids=["evidence_1"],
    )
    assert len(forecasts) == 1
    assert forecasts[0]["evidence_ids"] == ["evidence_1"]
    assert forecasts[0]["horizon"]
    assert forecasts[0]["trigger_conditions"]
    assert forecasts[0]["disconfirming_conditions"]
    assert forecasts[0]["uncertainty"] == "high"


def test_join_text_values_preserves_structured_ai_steps_without_crashing() -> None:
    rendered = _join_text_values(
        [
            {"step": "Inspect exact source chunks", "success_criteria": "Every claim has an evidence id"},
            {"title": "Run the baseline", "description": "Record latency and failure cases"},
            "Compare the treatment",
        ],
        separator=" / ",
        limit=3,
    )

    assert rendered == (
        "Inspect exact source chunks: Every claim has an evidence id / "
        "Run the baseline: Record latency and failure cases / Compare the treatment"
    )


def test_exploration_planner_normalizes_named_documents_into_atomic_contract() -> None:
    task = _normalize_exploration_task_contract(
        {
            "task_type": "source_document_reread",
            "query": (
                "site:github.com/mit-han-lab/kernel-design-agents "
                "docs/agent-flow.md prompts/basic-flow.md CLAUDE.md "
                "commits releases issues experiments"
            ),
            "rationale": (
                "Collect the full KDA workflow and repository history to separate "
                "implemented behavior from aspirational commentary."
            ),
            "status": "candidate",
        }
    )

    assert task["contract_version"] == "atomic_exploration_v1"
    assert task["evidence_targets"] == [
        "docs/agent-flow.md",
        "prompts/basic-flow.md",
        "CLAUDE.md",
    ]
    assert task["atomic_acceptance"]["required_target_tokens"] == task["evidence_targets"]
    assert task["atomic_acceptance"]["minimum_target_matches"] == 3
    assert task["atomic_acceptance"]["minimum_document_chars"] >= 120
    assert task["minimum_independent_sources"] == 1
    assert task["allow_noncritical_gaps"] is True
    assert task["success_criteria"]
    assert any("repository history" in item.lower() for item in task["non_goals"])
    assert any("child task" in item.lower() for item in task["non_goals"])


def test_exploration_planner_keeps_urls_and_named_files_in_same_contract() -> None:
    task = _normalize_exploration_task_contract(
        {
            "task_type": "source_document_reread",
            "query": (
                "https://github.com/mit-han-lab/kernel-design-agents "
                "docs/agent-flow.md prompts/basic-flow.md"
            ),
            "evidence_targets": [
                "https://arxiv.org/pdf/2601.00227v1",
                "https://arxiv.org/abs/2601.00227v1",
                "publication pub_arxiv_2601_00227v1 document chunks",
                "Repository document path docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf",
            ],
        }
    )

    assert task["evidence_targets"] == [
        "https://arxiv.org/pdf/2601.00227v1",
        "https://arxiv.org/abs/2601.00227v1",
        "publication pub_arxiv_2601_00227v1 document chunks",
        "Repository document path docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf",
    ]
    assert task["atomic_acceptance"]["required_target_tokens"] == [
        "2601.00227v1",
        "docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf",
    ]
    assert task["atomic_acceptance"]["minimum_target_matches"] == 2
    assert task["atomic_acceptance"]["minimum_distinct_urls"] == 2


def test_exploration_planner_keeps_repository_roots_when_they_are_the_products() -> None:
    task = _normalize_exploration_task_contract(
        {
            "task_type": "lab_strategy_backfill",
            "query": "Produce one repository-backed program-continuity matrix.",
            "evidence_targets": [
                "https://github.com/mit-han-lab/kernel-design-agents",
                "https://github.com/mit-han-lab/KernelWiki",
            ],
        }
    )

    assert task["atomic_acceptance"]["required_target_tokens"] == task["evidence_targets"]
    assert task["atomic_acceptance"]["minimum_target_matches"] == 2
    assert task["atomic_acceptance"]["minimum_distinct_urls"] == 2


def _seed_source(conn: sqlite3.Connection, source_id: str = "src_openai_research") -> None:
    ensure_runtime_source(
        conn,
        source_id=source_id,
        name="OpenAI Research",
        source_type="research_page",
        platform="web",
        collector="fixture",
        status="probation",
        tier=1,
        raw={"url": "https://openai.com/research/test"},
    )


def _seed_source_universe_stub(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    lifecycle_status: str = "candidate",
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url, lifecycle_status,
           trust_ceiling, parent_entity_id, privacy_scope, quality_json, admission_json,
           refresh_policy_json, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, 'developer_platform', ?, ?, 'commentary', NULL, 'public',
                '{}', '{}', '{}', ?, ?, '{}')
        """,
        (
            source_id,
            f"identity:{source_id}",
            source_id,
            f"https://example.com/{source_id}",
            lifecycle_status,
            now,
            now,
        ),
    )
    conn.commit()


@pytest.mark.parametrize(
    ("module_path", "runner", "lane_id", "expected_semantic_review"),
    [
        (
            "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
            _expansion_ai_lane_payload,
            "paper_lineage_agent",
            False,
        ),
        (
            "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
            _expansion_ai_lane_payload,
            "deep_loop_synthesis_agent",
            True,
        ),
        (
            "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
            _invention_ai_lane_payload,
            "experiment_designer_agent",
            False,
        ),
        (
            "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
            _invention_ai_lane_payload,
            "scientific_skeptic_agent",
            True,
        ),
        (
            "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
            _daily_ai_lane_payload,
            "paper_research_agent",
            False,
        ),
        (
            "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
            _daily_ai_lane_payload,
            "skeptical_qa_agent",
            True,
        ),
    ],
)
def test_specialist_lanes_defer_semantic_review_to_qa_and_synthesis(
    tmp_path: Path,
    monkeypatch,
    module_path: str,
    runner,
    lane_id: str,
    expected_semantic_review: bool,
) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"summary": "grounded fixture output"}

    monkeypatch.setattr(module_path, fake_quality_checked_ai_agent)
    kwargs: dict[str, Any] = {
        "topic": {"id": "topic_test", "title": "Test Topic"},
        "context": {},
        "lane_id": lane_id,
        "fallback": {"summary": "fallback"},
        "artifact_dir": tmp_path,
        "run_id": "lane_policy_test",
        "ai_mode": "dynamic",
    }
    if runner is _invention_ai_lane_payload:
        kwargs["invention"] = {}

    runner(**kwargs)

    assert captured["semantic_review"] is expected_semantic_review
    assert captured["allow_dispatch"] is False


def test_deep_loop_synthesis_contract_requires_integrated_grounded_research() -> None:
    contract = _expansion_lane_contract("deep_loop_synthesis_agent")

    assert {
        "cross_lane_synthesis",
        "integrated_findings",
        "research_hypotheses",
        "method_transfer",
        "experiment_protocol",
        "personal_research_paths",
        "next_moves",
    } <= set(contract)
    finding = contract["integrated_findings"][0]
    assert {
        "claim",
        "claim_type",
        "evidence_ids",
        "source_urls",
        "mechanism",
        "uncertainty",
    } <= set(finding)
    hypothesis = contract["research_hypotheses"][0]
    assert {"hypothesis", "evidence_ids", "falsification", "experiment"} <= set(hypothesis)
    assert {
        "objective",
        "baseline",
        "variables",
        "controls",
        "metrics",
        "repetitions",
        "compute",
        "success_criteria",
        "failure_criteria",
    } <= set(contract["experiment_protocol"])
    assert {
        "topic_id",
        "phase",
        "pack_reported_counts",
        "accepted_specialist_lanes",
        "active_blockers",
        "resolved_in_this_loop",
        "experiment_readiness",
        "evidence_boundary",
        "deduplication_rule",
        "promotion_rule",
    } <= set(contract["loop_state"])


def test_deep_loop_synthesis_prompt_forbids_topic_identity_as_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, Any] = {}

    def fake_run_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"topic_id": "topic_real"}

    monkeypatch.setattr(
        research_expansion_module,
        "run_quality_checked_ai_agent",
        fake_run_quality_checked_ai_agent,
    )

    _expansion_ai_lane_payload(
        topic={"id": "topic_real", "title": "A bounded topic"},
        context={
            "signals": [],
            "timeline": [],
            "publications": [],
            "edges": [],
            "labs": [],
            "source_documents": [],
        },
        lane_id="deep_loop_synthesis_agent",
        fallback={},
        artifact_dir=tmp_path,
        run_id="run_test",
        ai_mode="dynamic",
    )

    assert "topic.id is a grouping identity, never an evidence id" in captured["task"]


def test_experiment_designer_contract_targets_executable_hypotheses_and_blueprints() -> None:
    contract = _invention_lane_contract("experiment_designer_agent")

    hypothesis = contract["invention_hypotheses"][0]
    assert {
        "title",
        "claim",
        "layer",
        "confidence",
        "evidence_ids",
        "predicted_observation",
        "disconfirming_evidence",
    } <= set(hypothesis)
    blueprint = contract["experiment_blueprints"][0]
    assert {
        "tier",
        "title",
        "dataset",
        "baseline",
        "code_plan",
        "evaluation_metric",
        "compute_estimate",
        "falsification_criteria",
        "steps",
        "expected_artifacts",
    } <= set(blueprint)


def test_daily_heavy_topic_selection_reserves_finance_and_infra_topics(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        topic_rows = [
            ("topic_formal_reasoning", "Formal Reasoning", 95.0),
            ("topic_safety_runtime", "Safety Runtime", 90.0),
            ("topic_hosted_execution", "Hosted Execution", 88.0),
            ("topic_research_workflow", "Research Workflow", 86.0),
            ("topic_ai_for_science", "AI for Science", 84.0),
            ("topic_ai_capital", "AI Capital", 52.0),
            ("topic_ai_infra", "AI Infrastructure", 49.0),
        ]
        for topic_id, title, strength in topic_rows:
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength, layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, 'src_fixture', ?, ?, 'fact', 'public', ?, '{}')
                """,
                (
                    f"te_{topic_id}",
                    topic_id,
                    f"norm_{topic_id}",
                    f"https://example.com/{topic_id}",
                    strength,
                    now,
                ),
            )
        conn.commit()

        selected = _select_topics(conn, limit=5)

    selected_ids = [str(item["id"]) for item in selected]
    assert "topic_ai_capital" in selected_ids
    assert "topic_ai_infra" in selected_ids
    assert len(selected_ids) == 5


def test_daily_heavy_topic_selection_prioritizes_current_run_signals(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        topics = (
            ("topic_ai_capital", "Historical fixed window", "norm_historical", 99.0),
            ("topic_current_alpha", "Current Alpha", "norm_current_alpha", 62.0),
            ("topic_current_beta", "Current Beta", "norm_current_beta", 61.0),
        )
        for topic_id, title, normalized_event_id, strength in topics:
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, 'src_fixture', ?, ?, 'fact', 'public', ?, '{}')
                """,
                (
                    f"te_{topic_id}",
                    topic_id,
                    normalized_event_id,
                    f"https://example.com/{normalized_event_id}",
                    strength,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO candidate_items
                  (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
                   evidence_json, evidence_count, first_seen_at, last_seen_at)
                VALUES (?, 'event', 'normalized_event', ?, ?, 'accepted', 'p1', '{}', 1, ?, ?)
                """,
                (
                    f"cand_{normalized_event_id}",
                    normalized_event_id,
                    f"fingerprint_{normalized_event_id}",
                    now,
                    now,
                ),
            )
        for normalized_event_id, score in (
            ("norm_current_alpha", 91.0),
            ("norm_current_beta", 87.0),
        ):
            conn.execute(
                """
                INSERT INTO signal_scores
                  (id, candidate_id, run_id, algorithm_version, features_json, final_score,
                   noise_penalty, llm_adjustment, explanation, status, created_at)
                VALUES (?, ?, 'run-current', 'test', '{}', ?, 0, 0, 'current run', 'accepted', ?)
                """,
                (
                    f"score_{normalized_event_id}",
                    f"cand_{normalized_event_id}",
                    score,
                    now,
                ),
            )
        conn.commit()

        selected = _select_topics(conn, limit=2, run_id="run-current")

    assert [str(item["id"]) for item in selected] == [
        "topic_current_alpha",
        "topic_current_beta",
    ]


def test_daily_heavy_continues_current_invention_cohort(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        for topic_id, title, strength in (
            ("topic_global_hot", "Global Hot", 99.0),
            ("topic_record_a", "Record A", 62.0),
            ("topic_record_b", "Record B", 61.0),
        ):
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, 'src_fixture', ?, ?, 'fact', 'public', ?, '{}')
                """,
                (
                    f"te_{topic_id}",
                    topic_id,
                    f"norm_{topic_id}",
                    f"https://example.com/{topic_id}",
                    strength,
                    now,
                ),
            )
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES ('invention-current', 'run-current', 'research-invention', 'completed', ?,
                    ?, ?, '{}')
            """,
            (json.dumps(["topic_record_a", "topic_record_b"]), now, now),
        )
        conn.commit()

        selected = _select_topics(conn, limit=2, run_id="run-current")

    assert [str(item["id"]) for item in selected] == [
        "topic_record_a",
        "topic_record_b",
    ]


def test_deep_research_stages_honor_explicit_topic_ids(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        for topic_id, title, strength in (
            ("topic_ranked_first", "Ranked First", 99.0),
            ("topic_agent_runtime", "Agent Runtime", 12.0),
        ):
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, 'src_fixture', ?, ?, 'fact', 'public', ?, '{}')
                """,
                (
                    f"te_{topic_id}",
                    topic_id,
                    f"norm_{topic_id}",
                    f"https://example.com/{topic_id}",
                    strength,
                    now,
                ),
            )
        conn.commit()

        run_research_expansion(
            conn,
            run_id="targeted_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=(),
            topic_ids=("topic_agent_runtime",),
        )
        run_research_invention(
            conn,
            run_id="targeted_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=(),
            topic_ids=("topic_agent_runtime",),
        )
        run_daily_heavy_analysis(
            conn,
            run_id="targeted_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=(),
            topic_ids=("topic_agent_runtime",),
        )
        selected = {
            row["contract_id"]: json.loads(row["selected_topics_json"])
            for row in conn.execute(
                """
                SELECT contract_id, selected_topics_json
                FROM analysis_runs
                WHERE run_id IN ('targeted_expansion', 'targeted_invention', 'targeted_daily')
                """
            ).fetchall()
        }

    assert selected == {
        "research-expansion": ["topic_agent_runtime"],
        "research-invention": ["topic_agent_runtime"],
        "daily-heavy-intelligence": ["topic_agent_runtime"],
    }


def test_daily_heavy_topic_selection_expands_broad_research_windows(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        topic_rows = [
            ("topic_formal_reasoning", "Formal Reasoning", 95.0),
            ("topic_safety_runtime", "Safety Runtime", 90.0),
            ("topic_hosted_execution", "Hosted Execution", 88.0),
            ("topic_research_workflow", "Research Workflow", 30.0),
            ("topic_ai_for_science", "AI for Science", 25.0),
            ("topic_ai_capital", "AI Capital", 52.0),
            ("topic_ai_infra", "AI Infrastructure", 49.0),
            ("topic_agent_runtime", "Agent Runtime", 45.0),
        ]
        for topic_id, title, strength in topic_rows:
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength, layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, 'src_fixture', ?, ?, 'fact', 'public', ?, '{}')
                """,
                (
                    f"te_{topic_id}",
                    topic_id,
                    f"norm_{topic_id}",
                    f"https://example.com/{topic_id}",
                    strength,
                    now,
                ),
            )
        conn.commit()

        selected = _select_topics(conn, limit=8)

    selected_ids = [str(item["id"]) for item in selected]
    assert "topic_research_workflow" in selected_ids
    assert "topic_ai_for_science" in selected_ids
    assert "topic_ai_capital" in selected_ids
    assert "topic_ai_infra" in selected_ids
    assert len(selected_ids) == 8


def test_reasoning_transparency_does_not_imply_formal_reasoning() -> None:
    text = (
        "LLM reasoning transparency, interpretability, misuse, misalignment, and debugging "
        "for DiffusionGemma latent computation."
    )
    paper_topics = _topic_ids_for_paper(text)
    inferred_topics = infer_topic_ids(text)

    assert "topic_safety_runtime" in paper_topics
    assert "topic_safety_runtime" in inferred_topics
    assert "topic_formal_reasoning" not in paper_topics
    assert "topic_formal_reasoning" not in inferred_topics

    formal_text = "A theorem proving system builds formal lemma graphs for mathematical proof search."
    assert "topic_formal_reasoning" in _topic_ids_for_paper(formal_text)
    assert "topic_formal_reasoning" in infer_topic_ids(formal_text)


def test_paper_topic_inference_does_not_overassign_agent_or_workflow_topics() -> None:
    biomedical_text = (
        "Automated Standardization of Legacy Biomedical Metadata Using an Ontology-Constrained LLM Agent. "
        "Scientific metadata are incomplete and require ontology constraints for FAIR dataset reuse."
    )
    tts_text = (
        "How Do Instructions Shape Speech? Cross-Attention Attribution for Style-Captioned Text-to-Speech "
        "studies voice style, acoustic output, and controllability in speech diffusion models."
    )
    moe_text = (
        "Toward Calibrated Mixture-of-Experts Under Distribution Shift studies predictive uncertainty, "
        "router entropy, calibration, and shifted accuracy."
    )
    tool_agent_text = (
        "LedgerAgent: Structured State for Policy-Adherent Tool-Calling Agents studies tool-calling agent "
        "runtime state, planner behavior, and policy-adherent workflows."
    )

    biomedical_topics = _topic_ids_for_paper(biomedical_text)
    tts_topics = _topic_ids_for_paper(tts_text)
    moe_topics = _topic_ids_for_paper(moe_text)
    tool_agent_topics = _topic_ids_for_paper(tool_agent_text)

    assert "topic_agent_runtime" not in biomedical_topics
    assert "topic_ai_for_science" in biomedical_topics
    assert "topic_research_workflow" not in tts_topics
    assert tts_topics == ["topic_ai_research_methods"]
    assert "topic_research_workflow" not in moe_topics
    assert moe_topics == ["topic_ai_research_methods"]
    assert "topic_agent_runtime" in tool_agent_topics


def test_topic_backfill_refines_stale_overbroad_paper_topic_ids() -> None:
    text = (
        "Toward Calibrated Mixture-of-Experts Under Distribution Shift studies predictive uncertainty, "
        "router entropy, calibration, and shifted accuracy."
    )

    refined = refine_topic_ids(
        ["topic_agent_runtime", "topic_research_workflow"],
        text,
        source_type="paper",
    )

    assert refined == ["topic_ai_research_methods"]


def test_source_candidates_do_not_enter_formal_daily_heavy_context(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES
              ('topic_candidate_only', 'AI Research Methods', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO sources
              (id, name, type, platform, status, tier, collector, raw_json)
            VALUES
              ('src_candidate_noise', 'Candidate noise', 'paper_index', 'openalex',
               'candidate', 3, 'deep_research_source_discovery', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES
              ('topic_ev_candidate_noise', 'topic_candidate_only', 'source_candidate',
               'src_candidate_noise', 'src_candidate_noise',
               'https://openalex.org/W-NOISE', 58, 'inference', 'public', ?, '{}')
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, raw_json, created_at, updated_at)
            VALUES
              ('doc_candidate_noise', 'norm_candidate_noise',
               'https://openalex.org/W-NOISE',
               'Contested urbanisms: heritage and housing in Jakarta',
               'paper_index', 'public', 'public', 'fixture', '{}', ?, ?)
            """,
            (now, now),
        )
        text = "Urban heritage, housing politics, and Jakarta kampungs."
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES
              ('chunk_candidate_noise', 'doc_candidate_noise', 0, '[]', ?, ?,
               'hash_candidate_noise', '{}', ?)
            """,
            (text, len(text), now),
        )
        conn.commit()

        context = _topic_context(conn, "topic_candidate_only")
        selected = _select_topics(conn, limit=5)
        explicit = select_active_topics_by_ids(conn, ["topic_candidate_only"])

    assert context["signals"] == []
    assert context["source_documents"] == []
    assert all(topic["id"] != "topic_candidate_only" for topic in selected)
    assert explicit == []


def test_topic_context_keeps_primary_evidence_but_excludes_internal_synthesis(
    tmp_path: Path,
) -> None:
    now = "2026-08-10T00:00:00Z"
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_official_lab",
            name="Official Lab",
            source_type="official_blog",
            platform="web",
            collector="fixture",
            status="active",
            tier=1,
        )
        ensure_runtime_source(
            conn,
            source_id="src_deep_research_agent",
            name="Deep Research Agent",
            source_type="deep_research_agent",
            platform="getinformation",
            collector="fixture",
            status="active",
            tier=1,
        )
        _raw_primary, norm_primary = insert_raw_normalized_event(
            conn,
            source_id="src_official_lab",
            url="https://example.com/lab/original-result",
            title="Original laboratory result",
            normalized={
                "title": "Original laboratory result",
                "summary": "The lab reports a measured result with a documented method.",
                "topic_ids": ["topic_ai_for_science"],
                "published_at": now,
            },
            raw_payload={"fixture": True},
            provenance={"collector": "fixture"},
            canonical_url="https://example.com/lab/original-result",
            event_key="https://example.com/lab/original-result",
        )
        _raw_synthesis, norm_synthesis = insert_raw_normalized_event(
            conn,
            source_id="src_deep_research_agent",
            url="getinfo://exploration-synthesis/task-noisy",
            title="Synthesis: AI for science follow-up evidence",
            normalized={
                "title": "Synthesis: AI for science follow-up evidence",
                "summary": "Generated synthesis whose cited papers are unrelated to the topic.",
                "topic_ids": ["topic_ai_for_science"],
                "published_at": now,
            },
            raw_payload={"fixture": True},
            provenance={"collector": "deep_research_agent"},
            canonical_url="getinfo://exploration-synthesis/task-noisy",
            event_key="getinfo://exploration-synthesis/task-noisy",
        )
        _raw_external, norm_external = insert_raw_normalized_event(
            conn,
            source_id="src_deep_research_agent",
            url="https://example.com/follow-up/verified-result",
            title="Verified external follow-up",
            normalized={
                "title": "Verified external follow-up",
                "summary": "An externally hosted result found by the research agent.",
                "source_type": "web_search",
                "topic_ids": ["topic_ai_for_science"],
                "published_at": now,
            },
            raw_payload={"fixture": True},
            provenance={"collector": "deep_research_agent"},
            canonical_url="https://example.com/follow-up/verified-result",
            event_key="https://example.com/follow-up/verified-result",
        )
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_ai_for_science', 'AI for Science', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        for suffix, normalized_event_id, source_id, source_url in (
            (
                "primary",
                norm_primary,
                "src_official_lab",
                "https://example.com/lab/original-result",
            ),
            (
                "synthesis",
                norm_synthesis,
                "src_deep_research_agent",
                "getinfo://exploration-synthesis/task-noisy",
            ),
            (
                "external",
                norm_external,
                "src_deep_research_agent",
                "https://example.com/follow-up/verified-result",
            ),
        ):
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
                   strength, layer, privacy_level, observed_at, raw_json)
                VALUES (?, 'topic_ai_for_science', 'normalized_event', ?, ?, ?,
                        80, 'fact', 'public', ?, '{}')
                """,
                (f"topic_evidence_{suffix}", normalized_event_id, source_id, source_url, now),
            )
            document_id = f"doc_{suffix}"
            conn.execute(
                """
                INSERT INTO source_documents
                  (id, normalized_event_id, source_url, title, source_type,
                   privacy_scope, license_status, extraction_method, raw_json,
                   created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'public', 'public', ?, '{}', ?, ?)
                """,
                (
                    document_id,
                    normalized_event_id,
                    source_url,
                    (
                        "Original laboratory result"
                        if suffix == "primary"
                        else "Generated synthesis"
                        if suffix == "synthesis"
                        else "Verified external follow-up"
                    ),
                    (
                        "official_blog"
                        if suffix == "primary"
                        else "deep_research_synthesis"
                        if suffix == "synthesis"
                        else "web_search"
                    ),
                    "markdown_artifact" if suffix == "synthesis" else "readability",
                    now,
                    now,
                ),
            )
            text = (
                "Primary source method, measurement, baseline, evaluation protocol, and result "
                "with enough original detail for evidence-bound scientific analysis."
                if suffix == "primary"
                else (
                    "Generated synthesis that repeats the query but lists unrelated evidence "
                    "and therefore must not be promoted as an original source document."
                    if suffix == "synthesis"
                    else "Externally hosted evidence discovered by an agent, with enough method, "
                    "measurement, baseline, and evaluation detail for grounded analysis."
                )
            )
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count,
                   content_hash, raw_json, created_at)
                VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
                """,
                (
                    f"chunk_{suffix}",
                    document_id,
                    text,
                    len(text),
                    f"hash_{suffix}",
                    now,
                ),
            )
        conn.commit()

        context = _topic_context(conn, "topic_ai_for_science")

    assert {
        item["normalized_event_id"] for item in context["signals"]
    } == {norm_primary, norm_external}
    assert {item["document_id"] for item in context["source_documents"]} == {
        "doc_primary",
        "doc_external",
    }


def test_topic_backfill_can_build_a_source_scoped_focus_topic(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        for source_id, title in (
            ("src_focus", "Kernel Design Agents"),
            ("src_unrelated", "Unrelated agent runtime item"),
        ):
            ensure_runtime_source(
                conn,
                source_id=source_id,
                name=title,
                source_type="research_page",
                platform="web",
                collector="fixture",
                status="probation",
                tier=1,
                raw={},
            )
            insert_raw_normalized_event(
                conn,
                source_id=source_id,
                url=f"https://example.test/{source_id}",
                title=title,
                normalized={
                    "title": title,
                    "summary": "Agent runtime workflow benchmark and reproducibility evidence.",
                    "topic_ids": ["topic_agent_runtime"],
                    "published_at": "2026-07-21T00:00:00Z",
                },
                raw_payload={"fixture": True},
                provenance={"collector": "fixture"},
                canonical_url=f"https://example.test/{source_id}",
                event_key=f"https://example.test/{source_id}",
            )
        conn.commit()

        result = assign_topics_and_backfill(
            conn,
            run_id="focused_topic_run",
            artifact_dir=tmp_path,
            source_ids=("src_focus",),
            focus_topic_ids=("topic_kernel_design_autoresearch",),
        )
        focus_rows = conn.execute(
            """
            SELECT te.source_id, te.ref_id
            FROM topic_evidence te
            WHERE te.topic_id='topic_kernel_design_autoresearch'
            ORDER BY te.source_id
            """
        ).fetchall()

    assert result["selected_event_count"] == 1
    assert result["focus_topic_ids"] == ["topic_kernel_design_autoresearch"]
    assert [(row["source_id"], row["ref_id"]) for row in focus_rows] == [
        ("src_focus", "norm_" + __import__("hashlib").sha256(
            "src_focus\nhttps://example.test/src_focus\nnorm".encode("utf-8")
        ).hexdigest()[:16])
    ]


def test_topic_backfill_removes_stale_unsupported_topic_rows(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_paper",
            name="Paper Source",
            source_type="paper",
            platform="web",
            collector="fixture",
            status="probation",
            tier=1,
            raw={},
        )
        raw_id, norm_id = insert_raw_normalized_event(
            conn,
            source_id="src_paper",
            url="https://arxiv.org/abs/2606.20544v1",
            title="Toward Calibrated Mixture-of-Experts Under Distribution Shift",
            normalized={
                "title": "Toward Calibrated Mixture-of-Experts Under Distribution Shift",
                "summary": "Predictive uncertainty, router entropy, calibration, and shifted accuracy.",
                "topic_ids": ["topic_agent_runtime", "topic_research_workflow"],
                "published_at": "2026-06-18T00:00:00Z",
            },
            raw_payload={"fixture": True},
            provenance={"collector": "fixture"},
            canonical_url="https://arxiv.org/abs/2606.20544v1",
            event_key="https://arxiv.org/abs/2606.20544v1",
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_agent_runtime', 'Agent Runtime', 'active', 'p1', '{}',
                    '2026-06-18T00:00:00Z', '2026-06-18T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength, layer, privacy_level, observed_at, raw_json)
            VALUES ('stale_ev', 'topic_agent_runtime', 'normalized_event', ?, 'src_paper',
                    'https://arxiv.org/abs/2606.20544v1', 90, 'fact', 'public',
                    '2026-06-18T00:00:00Z', '{}')
            """,
            (norm_id,),
        )
        conn.execute(
            """
            INSERT INTO topic_timeline
              (id, topic_id, event_date, title, ref_id, source_url, layer, importance, raw_json)
            VALUES ('stale_tl', 'topic_agent_runtime', '2026-06-18',
                    'Toward Calibrated Mixture-of-Experts Under Distribution Shift', ?,
                    'https://arxiv.org/abs/2606.20544v1', 'fact', 90, '{}')
            """,
            (norm_id,),
        )
        conn.commit()

        assign_topics_and_backfill(conn, run_id="stale_topic_test", artifact_dir=tmp_path)

        stale_evidence = conn.execute(
            "SELECT COUNT(*) FROM topic_evidence WHERE ref_id = ? AND topic_id = 'topic_agent_runtime'",
            (norm_id,),
        ).fetchone()[0]
        stale_timeline = conn.execute(
            "SELECT COUNT(*) FROM topic_timeline WHERE ref_id = ? AND topic_id = 'topic_agent_runtime'",
            (norm_id,),
        ).fetchone()[0]
        refined_evidence = conn.execute(
            "SELECT COUNT(*) FROM topic_evidence WHERE ref_id = ? AND topic_id = 'topic_ai_research_methods'",
            (norm_id,),
        ).fetchone()[0]

    assert raw_id
    assert stale_evidence == 0
    assert stale_timeline == 0
    assert refined_evidence == 1


def test_topic_backfill_preserves_record_bound_research_topic(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_lab_record",
            name="Lab Record",
            source_type="official_blog",
            platform="web",
            collector="fixture",
            status="probation",
            tier=1,
            raw={},
        )
        _raw_id, norm_id = insert_raw_normalized_event(
            conn,
            source_id="src_lab_record",
            url="https://lab.example/specific-result",
            title="Specific result",
            normalized={
                "title": "Specific result",
                "summary": "A concrete evaluation result without broad taxonomy keywords.",
                "published_at": "2026-08-10T00:00:00Z",
                "topic_ids": ["topic_record_specific"],
            },
            raw_payload={"fixture": True},
            provenance={"collector": "fixture"},
            canonical_url="https://lab.example/specific-result",
            event_key="https://lab.example/specific-result",
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_record_specific', 'Record Specific', 'active', 'p0',
                    '{"scope":"edition_record"}',
                    '2026-08-10T00:00:00Z', '2026-08-10T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('record_ev', 'topic_record_specific', 'normalized_event', ?,
                    'src_lab_record', 'https://lab.example/specific-result', 82,
                    'fact', 'public', '2026-08-10T00:00:00Z', '{}')
            """,
            (norm_id,),
        )
        conn.execute(
            """
            INSERT INTO topic_timeline
              (id, topic_id, event_date, title, ref_id, source_url, layer, importance, raw_json)
            VALUES ('record_tl', 'topic_record_specific', '2026-08-10', 'Specific result', ?,
                    'https://lab.example/specific-result', 'fact', 82, '{}')
            """,
            (norm_id,),
        )
        conn.commit()

        assign_topics_and_backfill(
            conn,
            run_id="record_topic_refresh",
            artifact_dir=tmp_path,
            focus_topic_ids=("topic_record_specific",),
        )

        evidence_count = conn.execute(
            "SELECT COUNT(*) FROM topic_evidence WHERE topic_id='topic_record_specific' AND ref_id=?",
            (norm_id,),
        ).fetchone()[0]
        timeline_count = conn.execute(
            "SELECT COUNT(*) FROM topic_timeline WHERE topic_id='topic_record_specific' AND ref_id=?",
            (norm_id,),
        ).fetchone()[0]
        topic_title = conn.execute(
            "SELECT title FROM research_topics WHERE id='topic_record_specific'"
        ).fetchone()[0]

    assert evidence_count == 1
    assert timeline_count == 1
    assert topic_title == "Specific result"


def test_topic_backfill_skips_internal_deep_research_synthesis_events(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_deep_research_agent",
            name="Deep Research Agent",
            source_type="deep_research_agent",
            platform="internal",
            collector="fixture",
            status="probation",
            tier=1,
            raw={},
        )
        _raw_id, norm_id = insert_raw_normalized_event(
            conn,
            source_id="src_deep_research_agent",
            url="internal://synthesis/research-workflow",
            title="Synthesis: Research Workflow source document chunk reread claims mechanisms gaps",
            normalized={
                "title": "Synthesis: Research Workflow source document chunk reread claims mechanisms gaps",
                "summary": "Deep research synthesis. Evidence: How Do Instructions Shape Speech?",
                "topic_ids": ["topic_research_workflow"],
                "published_at": "2026-06-18T00:00:00Z",
            },
            raw_payload={"fixture": True},
            provenance={"collector": "deep_research_agent"},
            canonical_url="internal://synthesis/research-workflow",
            event_key="internal://synthesis/research-workflow",
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_research_workflow', 'Research Workflow', 'active', 'p1', '{}',
                    '2026-06-18T00:00:00Z', '2026-06-18T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength, layer, privacy_level, observed_at, raw_json)
            VALUES ('stale_internal_ev', 'topic_research_workflow', 'normalized_event', ?,
                    'src_deep_research_agent', 'internal://synthesis/research-workflow',
                    50, 'fact', 'public', '2026-06-18T00:00:00Z', '{}')
            """,
            (norm_id,),
        )
        _raw_external, external_norm_id = insert_raw_normalized_event(
            conn,
            source_id="src_deep_research_agent",
            url="https://example.com/research-workflow/verified-follow-up",
            title="Verified external research workflow follow-up",
            normalized={
                "title": "Verified external research workflow follow-up",
                "summary": "An externally hosted source found by the deep research agent.",
                "source_type": "web_search",
                "topic_ids": ["topic_research_workflow"],
                "published_at": "2026-06-18T00:00:00Z",
            },
            raw_payload={"fixture": True},
            provenance={"collector": "deep_research_agent"},
            canonical_url="https://example.com/research-workflow/verified-follow-up",
            event_key="https://example.com/research-workflow/verified-follow-up",
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('external_agent_ev', 'topic_research_workflow', 'normalized_event', ?,
                    'src_deep_research_agent',
                    'https://example.com/research-workflow/verified-follow-up',
                    70, 'fact', 'public', '2026-06-18T00:00:00Z', '{}')
            """,
            (external_norm_id,),
        )
        conn.commit()

        assign_topics_and_backfill(
            conn,
            run_id="internal_skip_test",
            artifact_dir=tmp_path,
            source_ids=("src_not_related_to_internal_synthesis",),
        )

        evidence_count = conn.execute(
            "SELECT COUNT(*) FROM topic_evidence WHERE ref_id = ?",
            (norm_id,),
        ).fetchone()[0]
        timeline_count = conn.execute(
            "SELECT COUNT(*) FROM topic_timeline WHERE ref_id = ?",
            (norm_id,),
        ).fetchone()[0]
        external_evidence_count = conn.execute(
            "SELECT COUNT(*) FROM topic_evidence WHERE ref_id = ?",
            (external_norm_id,),
        ).fetchone()[0]

    assert evidence_count == 0
    assert timeline_count == 0
    assert external_evidence_count == 1


def test_developer_platform_signal_does_not_drift_to_proof_search() -> None:
    signal = {
        "title": "Google I/O 2026 Developer Highlights",
        "summary": "Gemini 3.5 Flash, Google Antigravity, agentic developer tools, and prompt-to-production application workflows.",
    }
    reading = {
        "key_claims": [
            "At Google I/O 2026, Google introduced Gemini 3.5 Flash and developer tools for agentic production-ready applications.",
            "The update highlights Google Antigravity and model speed for real-world agentic workflows.",
        ]
    }

    profile = _record_domain_profile(signal, reading)
    fallback = {
        "domain_profile": profile,
        "mechanism_explanation": profile["mechanism"],
    }
    merged = _merge_record_insight(
        fallback,
        {
            "mechanism_explanation": (
                "Treat formal-reasoning signals as proof-search systems with theorem lemmas and proof assistants."
            ),
            "_ai": {"status": "pass", "provider": "fake"},
        },
    )

    assert "agent" in profile["domain"] or "developer platform" in profile["domain"]
    assert "proof-search" not in merged["mechanism_explanation"]
    assert "agent-runtime signals" in merged["mechanism_explanation"]


def test_spatial_robotics_paper_does_not_drift_to_formal_reasoning() -> None:
    signal = {
        "title": "Latent Gaussian Splatting for 4D Panoptic Occupancy Tracking",
        "summary": (
            "Capturing 4D spatiotemporal scene structure is crucial for robots in dynamic environments. "
            "The method targets 4D panoptic occupancy tracking with instance-level reasoning."
        ),
    }
    reading = {
        "key_claims": [
            "Latent Gaussian Splatting represents dynamic scenes for robot perception with 4D occupancy and temporal association.",
            "The work addresses limitations of bounding-box tracking and 3D occupancy without explicit instance-level temporal reasoning.",
        ]
    }

    profile = _record_domain_profile(signal, reading)

    assert profile["domain"] == "spatial intelligence and robotics world models"
    assert "world-model/robotics representation" in profile["mechanism"]
    assert "proof" not in profile["mechanism"].lower()
    assert "lemma" not in profile["mechanism"].lower()


def test_tts_attribution_paper_gets_record_specific_domain_profile() -> None:
    signal = {
        "title": "Style-captioned text-to-speech with cross-attention attribution",
        "summary": "The paper studies text-to-speech style control, voice characteristics, and acoustic output.",
    }
    reading = {
        "key_claims": [
            "CapSpeech uses cross-attention attribution to reveal which prompt tokens influence prosody, voice style, and generated acoustic output.",
        ]
    }

    profile = _record_domain_profile(signal, reading)

    assert profile["domain"] == "controllable speech generation interpretability"
    assert "token-level attribution" in profile["research_question"]
    assert "prosody" in profile["mechanism"]
    assert "TTS token-attribution controllability smoke test" == profile["experiment_title"]


def test_moe_calibration_paper_gets_record_specific_domain_profile() -> None:
    signal = {
        "title": "Toward calibrated mixture-of-experts under distribution shift",
        "summary": "A MoE calibration paper evaluates predictive uncertainty and router behavior under shifted distributions.",
    }
    reading = {
        "key_claims": [
            "The work asks whether calibrating individual experts is sufficient when the router changes assignments under distribution shift.",
        ]
    }

    profile = _record_domain_profile(signal, reading)

    assert profile["domain"] == "calibrated mixture-of-experts under distribution shift"
    assert "calibration-routing interaction" in profile["mechanism"]
    assert "expected calibration error" in profile["metric"]
    assert "MoE calibration under shift ablation" == profile["experiment_title"]


def test_scientific_collaborator_report_does_not_trigger_finance_profile() -> None:
    signal = {
        "title": "AI as a Scientific Collaborator January 2026",
        "summary": (
            "AI as a Scientific Collaborator from biology to black holes. "
            "Researchers use AI to read literature, debug code, analyze data, and plan experiments."
        ),
        "source_type": "research_page",
    }
    reading = {
        "key_claims": [
            "The report describes AI for science workflows and notes research productivity examples including semiconductors.",
            "The useful question is whether AI changes literature synthesis, code/debugging, data analysis, and experiment planning.",
        ]
    }

    profile = _record_domain_profile(signal, reading)

    assert profile["domain"] == "AI-accelerated scientific research workflow"
    assert "scientific productivity" in profile["research_question"]
    assert "market move" not in profile["research_question"].lower()
    assert "ticker" not in profile["dataset"].lower()


def test_record_insights_do_not_emit_generic_readme_templates() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "norm_science",
                "title": "AI as a Scientific Collaborator January 2026",
                "summary": (
                    "Researchers use AI to read literature, debug code, analyze data, and plan experiments."
                ),
                "source_type": "research_page",
                "url": "https://example.com/science.pdf",
            }
        ],
        "source_documents": [],
    }

    insight = _record_insights(context)["norm_science"]
    raw = json.dumps(insight, ensure_ascii=False)

    assert "This is useful for your private research OS" not in raw
    assert "Define the input/output schema" not in raw
    assert "Implement one baseline and one mechanism variant" not in raw
    assert "Build a tiny fixture from the original claim" not in raw
    assert "measurement quality may dominate headline capability" not in raw
    assert "the method may transfer only under stronger observability constraints" not in raw
    assert "claimed mechanism should improve a measurable failure mode" not in raw
    assert "AI-accelerated scientific research workflow" in raw
    assert "baseline" in raw
    assert "ablation" in raw
    assert insight["reader_brief"]["language"] == "zh-CN"
    assert "不是新闻摘要" in insight["reader_brief"]["core_judgment"]
    assert "第一步实验" in insight["reader_brief"]["experiment_path"]


def test_source_document_reading_skips_readme_installation_chunks() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_readme",
                "chunk_id": "chunk_readme_0",
                "title": "Demo Project README",
                "source_url": "https://github.com/example/demo#readme",
                "chunk_text": (
                    "# README\n\n"
                    "Getting started\n\n"
                    "Installation\n\n"
                    "pip install demo-package\n\n"
                    "Usage\n\n"
                    "Run demo --help to see command line options.\n\n"
                    "License\n\nMIT."
                ),
            }
        ]
    }

    reading = _source_document_reading(context)

    assert reading["chunk_count"] == 0
    assert reading["skipped_low_information_chunks"] == 1
    assert reading["key_claims"] == []
    assert reading["content_digest"] == ""


def test_document_grounding_marks_readme_chunks_low_information(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        raw_id, _norm_id = _seed_scored_event(conn, tmp_path, with_document=False)
        readme_path = tmp_path / "demo-readme.md"
        readme_path.write_text(
            "\n\n".join(
                [
                    "# README",
                    "Getting started with this demo repository.",
                    "Installation",
                    "pip install demo-package",
                    "Quickstart",
                    "Run `demo --help` to see available command line options.",
                    "Usage",
                    "This repository contains examples and setup instructions.",
                    "License",
                    "MIT.",
                ]
            ),
            encoding="utf-8",
        )
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
               size_bytes, created_at, raw_json)
            VALUES ('artifact_readme_doc', 'deep_test', ?, 'source_markdown', ?, NULL,
                    'text/markdown', ?, ?, '{}')
            """,
            (raw_id, str(readme_path), readme_path.stat().st_size, utc_now()),
        )
        conn.commit()

        result = ensure_source_documents(conn, run_id="deep_test", artifact_dir=tmp_path, max_documents=10)
        row = conn.execute("SELECT raw_json FROM document_chunks LIMIT 1").fetchone()
        span_count = conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0]

    chunk_meta = json.loads(row["raw_json"])
    assert result["document_count"] == 1
    assert result["chunk_count"] == 1
    assert result["usable_chunk_count"] == 0
    assert result["low_information_chunk_count"] == 1
    assert chunk_meta["content_quality"]["status"] == "low_information"
    assert chunk_meta["content_quality"]["reason"] == "boilerplate_or_readme"
    assert span_count == 0


def test_market_finance_lane_builds_catalyst_chain_from_market_snapshots() -> None:
    topic = {"id": "topic_ai_capital", "title": "AI Capital"}
    context = {
        "signals": [
            {
                "normalized_event_id": "norm_nvda",
                "title": "NVIDIA",
                "summary": "NVIDIA: 150.0 USD (+3.25%)",
                "source_type": "market_data",
                "layer": "fact",
                "privacy_level": "public",
                "symbol": "NVDA",
                "group_id": "ai_equities",
                "quote": {"symbol": "NVDA", "price": 150.0, "change_percent": 3.25},
                "url": "https://finance.yahoo.com/quote/NVDA",
            },
            {
                "normalized_event_id": "norm_tax",
                "title": "AI layoffs, Section 174 tax capitalization, capex pressure",
                "summary": "Section 174, layoffs, rates, capex, shareholder pressure and AI infrastructure are connected.",
                "source_type": "official_blog",
                "layer": "fact",
                "privacy_level": "public",
            },
        ],
        "timeline": [],
        "publications": [],
        "edges": [],
        "source_documents": [
            {
                "chunk_text": "Rates, Section 174 tax treatment, headcount reductions, data center capex, GPU orders, and shareholder margin pressure need separate verification."
            }
        ],
    }

    payload = _lane_payload(topic, context, "market_finance_agent")

    assert "Market evidence is present" not in payload["summary"]
    assert payload["market_snapshots"][0]["symbol"] == "NVDA"
    assert "GPU accelerator supply" in payload["market_snapshots"][0]["ai_infra_role"]
    assert {step["step"] for step in payload["catalyst_chain"]} >= {
        "macro_policy",
        "company_cost_structure",
        "ai_capex_supply_chain",
        "market_repricing",
    }
    assert "rates" in payload["policy_terms"]
    assert "tax_accounting" in payload["policy_terms"]
    assert payload["verification_tasks"]


def test_quality_gap_tasks_do_not_create_finance_backfill_for_unrelated_research_topic() -> None:
    artifact = {
        "topic_id": "topic_formal_reasoning",
        "topic_title": "Formal Reasoning",
        "source_links": [{"url": "https://example.com/reasoning"}],
        "source_document_context": {"chunk_count": 3},
        "paper_walkthroughs": [{"title": "A proof search paper"}],
        "people_graph_notes": {"edge_count": 0},
        "finance_policy_links": {
            "summary": "Current no finance evidence",
            "market_snapshots": [],
            "policy_terms": [],
            "catalyst_chain": [],
        },
        "qa_findings": {
            "rubric": {
                "scores": {
                    "document_grounding": 0.9,
                    "paper_walkthrough": 0.9,
                    "graph_linkage": 0.4,
                    "cross_domain_connection": 0.2,
                    "innovation_potential": 0.9,
                    "experiment_specificity": 0.9,
                    "method_transfer_quality": 0.9,
                    "forecast_specificity": 0.9,
                },
                "blockers": [],
            }
        },
    }

    task_types = {task["task_type"] for task in _quality_gap_tasks(artifact)}

    assert "people_graph_backfill" in task_types
    assert "finance_policy_backfill" not in task_types
    assert "paper_lineage_backfill" not in task_types


def test_quality_gap_tasks_compile_public_source_anchors_into_search_contracts() -> None:
    artifact = {
        "topic_id": "topic_kernel_design_autoresearch",
        "topic_title": "Kernel Design AutoResearch",
        "source_links": [
            {
                "url": "https://zhuanlan.zhihu.com/p/private-seed",
                "privacy_level": "private_personalized",
            }
        ],
        "source_document_context": {
            "chunk_count": 2,
            "chunks": [
                {
                    "chunk_id": "chunk_repo",
                    "document_id": "doc_repo",
                    "title": "mit-han-lab/kernel-design-agents",
                    "source_url": "https://github.com/mit-han-lab/kernel-design-agents",
                    "source_type": "github_repository",
                    "privacy_scope": "public",
                    "excerpt": (
                        "Kernel Design Agents is the MIT HAN Lab coder-verifier workflow "
                        "for the FlashInfer AI Kernel Generation Contest."
                    ),
                },
                {
                    "chunk_id": "chunk_private",
                    "document_id": "doc_private",
                    "title": "Private recommendation seed",
                    "source_url": "https://zhuanlan.zhihu.com/p/private-seed",
                    "source_type": "private_personalized_source_document",
                    "privacy_scope": "private_personalized",
                    "excerpt": "Private personalized context must not be copied into a public search task.",
                },
            ],
        },
        "paper_walkthroughs": [],
        "people_graph_notes": {"edge_count": 0},
        "finance_policy_links": {
            "market_snapshots": [],
            "catalyst_chain": [],
        },
        "qa_findings": {
            "rubric": {
                "scores": {
                    "document_grounding": 0.9,
                    "paper_walkthrough": 0.2,
                    "graph_linkage": 0.2,
                    "cross_domain_connection": 0.9,
                    "innovation_potential": 0.9,
                    "experiment_specificity": 0.9,
                    "method_transfer_quality": 0.9,
                    "forecast_specificity": 0.9,
                },
                "blockers": [],
            }
        },
    }

    tasks = _quality_gap_tasks(artifact)
    paper_task = next(task for task in tasks if task["task_type"] == "paper_lineage_backfill")
    people_task = next(task for task in tasks if task["task_type"] == "people_graph_backfill")

    for task in (paper_task, people_task):
        assert "https://github.com/mit-han-lab/kernel-design-agents" in task["query"]
        assert task["source_records"] == [
            {
                "chunk_id": "chunk_repo",
                "document_id": "doc_repo",
                "title": "mit-han-lab/kernel-design-agents",
                "url": "https://github.com/mit-han-lab/kernel-design-agents",
                "source_type": "github_repository",
                "privacy_scope": "public",
            }
        ]
        assert "https://zhuanlan.zhihu.com/p/private-seed" not in task["query"]
        assert "Private recommendation seed" not in task["query"]

    assert paper_task["provider_hints"][:4] == [
        "arxiv_api",
        "openalex",
        "github_repos",
        "brave_web",
    ]
    assert people_task["provider_hints"][:5] == [
        "brave_web",
        "github_repos",
        "arxiv_api",
        "openalex",
        "hn_algolia",
    ]


def _attach_markdown_artifact(
    conn: sqlite3.Connection,
    *,
    tmp_path: Path,
    raw_id: str,
    artifact_id: str = "artifact_research_doc",
) -> None:
    source_md = tmp_path / f"{artifact_id}.md"
    source_md.write_text(
        "\n\n".join(
            [
                "# Agent workflow benchmark with visible artifacts",
                "The original document explains how long-running agent workflows should preserve visible artifacts, run traces, source evidence, and recovery state.",
                "The research implication is that an agent report should not be rendered directly from a shallow summary. It should first build an inspectable analysis artifact grounded in document chunks.",
                "A minimal experiment can compare task recovery with document-grounded artifacts against task recovery from normalized summaries only.",
            ]
        ),
        encoding="utf-8",
    )
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, 'deep_test', ?, 'source_markdown', ?, NULL, 'text/markdown', ?, ?, ?)
        """,
        (
            artifact_id,
            raw_id,
            str(source_md),
            source_md.stat().st_size,
            utc_now(),
            json.dumps({"fixture": True, "purpose": "document_grounding"}, ensure_ascii=False),
        ),
    )
    conn.commit()


def _seed_scored_event(
    conn: sqlite3.Connection,
    tmp_path: Path | None = None,
    *,
    with_document: bool = False,
) -> tuple[str, str]:
    _seed_source(conn)
    raw_id, norm_id = insert_raw_normalized_event(
        conn,
        source_id="src_openai_research",
        url="https://openai.com/research/test",
        title="Agent workflow benchmark with visible artifacts",
        normalized={
            "title": "Agent workflow benchmark with visible artifacts",
            "summary": "Official paper and benchmark for long-running agent workflow artifacts.",
            "section": "research_labs",
            "priority": "p0",
            "commentary_source": False,
            "topic_ids": ["topic_agent_runtime", "topic_research_workflow"],
            "history": [
                {
                    "date": "2026-05-04",
                    "title": "Earlier artifact work",
                    "url": "https://openai.com/research/history",
                }
            ],
            "published_at": "2026-06-04T00:00:00Z",
            "fingerprint": "https://openai.com/research/test",
        },
        raw_payload={"fixture": True},
        provenance={"collector": "fixture", "source_id": "src_openai_research"},
        canonical_url="https://openai.com/research/test",
        event_key="https://openai.com/research/test",
    )
    if with_document and tmp_path is not None:
        _attach_markdown_artifact(conn, tmp_path=tmp_path, raw_id=raw_id)
    build_candidate_queue(conn)
    score_candidates(conn, run_id="deep_test", limit=100)
    return raw_id, norm_id


def _compile_topic_bound_blocked_experiment_closures(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
) -> dict[str, Any]:
    topic_ids = tuple(
        str(row[0])
        for row in conn.execute(
            """
            SELECT DISTINCT topic_id
            FROM experiment_blueprints
            WHERE topic_id IS NOT NULL
            ORDER BY topic_id
            """
        ).fetchall()
        if str(row[0] or "").strip()
    )
    assert topic_ids
    return prepare_strict_experiment_requests(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        repository_root=Path.cwd(),
        topic_ids=topic_ids,
        limit=max(1, len(topic_ids) * 4),
    )


def test_topic_backfill_and_daily_heavy_create_analysis_artifacts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        _accepted_live_daily_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _raw_id, norm_id = _seed_scored_event(conn, tmp_path, with_document=True)
        grounding_result = ensure_source_documents(conn, run_id="deep_test", artifact_dir=tmp_path, max_documents=10)
        topic_result = assign_topics_and_backfill(conn, run_id="deep_test", artifact_dir=tmp_path)
        expansion_result = run_research_expansion(conn, run_id="deep_test", artifact_dir=tmp_path, top_clusters=3)
        invention_result = run_research_invention(conn, run_id="deep_test", artifact_dir=tmp_path, top_clusters=3)
        _compile_topic_bound_blocked_experiment_closures(
            conn,
            run_id="deep_test",
            artifact_dir=tmp_path,
        )
        analysis_result = run_daily_heavy_analysis(
            conn,
            run_id="deep_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )

        topic_count = conn.execute("SELECT COUNT(*) FROM research_topics").fetchone()[0]
        timeline_count = conn.execute("SELECT COUNT(*) FROM topic_timeline").fetchone()[0]
        round_count = conn.execute("SELECT COUNT(*) FROM analysis_rounds").fetchone()[0]
        finding_count = conn.execute("SELECT COUNT(*) FROM analysis_findings").fetchone()[0]
        artifact_count = conn.execute("SELECT COUNT(*) FROM analysis_artifacts").fetchone()[0]
        artifact_row = conn.execute("SELECT artifact_json, quality_json FROM analysis_artifacts").fetchone()
        forecast_count = conn.execute("SELECT COUNT(*) FROM forecast_items").fetchone()[0]
        hypothesis_count = conn.execute("SELECT COUNT(*) FROM research_hypotheses").fetchone()[0]
        exploration_task_count = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0]
        expansion_task_row = conn.execute(
            """
            SELECT task_json
            FROM exploration_tasks
            WHERE json_extract(task_json, '$.generated_by') = 'research_expansion.mine'
            LIMIT 1
            """
        ).fetchone()
        record_task_row = conn.execute(
            """
            SELECT task_type, priority, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE json_extract(task_json, '$.generated_by') = 'daily_heavy_record_insight'
              AND json_extract(task_json, '$.source_record_id') = ?
            LIMIT 1
            """,
            (norm_id,),
        ).fetchone()
        idea_count = conn.execute("SELECT COUNT(*) FROM research_ideas").fetchone()[0]
        blueprint_count = conn.execute("SELECT COUNT(*) FROM experiment_blueprints").fetchone()[0]
        method_pattern_count = conn.execute("SELECT COUNT(*) FROM method_patterns").fetchone()[0]

    assert grounding_result["document_count"] >= 1
    assert grounding_result["chunk_count"] >= 1
    chunk_artifact = tmp_path / "document-chunks.jsonl"
    assert chunk_artifact.exists()
    chunk_lines = [json.loads(line) for line in chunk_artifact.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(chunk_lines) >= 1
    assert chunk_lines[0]["document_id"]
    assert chunk_lines[0]["chunk_id"]
    assert chunk_lines[0]["text"]
    assert topic_result["topic_count"] >= 1
    assert expansion_result["round_count"] >= 5
    assert expansion_result["hypothesis_count"] >= 1
    assert expansion_result["exploration_task_count"] >= 1
    assert expansion_task_row is not None
    expansion_task = json.loads(expansion_task_row[0])
    assert expansion_task["origin_run_id"] == "deep_test"
    assert expansion_task["analysis_run_id"].startswith("research_expansion_")
    assert expansion_task["contract_version"] == "atomic_exploration_v1"
    assert expansion_task["success_criteria"]
    assert expansion_task["non_goals"]
    assert expansion_task["atomic_acceptance"]
    assert invention_result["research_idea_count"] >= 1
    assert invention_result["experiment_blueprint_count"] >= 2
    assert invention_result["method_pattern_count"] >= 1
    assert topic_count >= 1
    assert timeline_count >= 2
    assert analysis_result["round_count"] >= 9
    assert analysis_result["analysis_artifact_count"] >= 1
    assert round_count >= 14
    assert artifact_count >= 1
    assert artifact_row is not None
    artifact_json = json.loads(artifact_row[0])
    quality_json = json.loads(artifact_row[1])
    assert "question_tree" in artifact_json
    assert "mechanism_explanation" in artifact_json
    assert artifact_json["source_document_reading"]["key_claims"]
    assert artifact_json["source_document_reading"]["evidence_excerpts"]
    assert norm_id in artifact_json["record_insights"]
    assert artifact_json["record_insights"][norm_id]["source_document_reading"]["key_claims"]
    assert artifact_json["record_insights"][norm_id]["research_problem_reframe"]["research_question"]
    assert artifact_json["record_insights"][norm_id]["novelty_gap_map"]["gaps"]
    assert artifact_json["record_insights"][norm_id]["method_transfer_candidates"]
    assert artifact_json["record_insights"][norm_id]["invention_hypotheses"]
    assert artifact_json["record_insights"][norm_id]["experiment_blueprints"]
    assert "implementation_steps" in artifact_json
    assert artifact_json["lab_strategy"]["summary"]
    assert artifact_json["paper_lineage"]["lineage_summary"]
    assert artifact_json["reproduction_plan"]["minimal_experiment"]
    assert artifact_json["latent_connections"]
    assert artifact_json["hypotheses"]
    assert artifact_json["opportunity_vectors"]
    assert artifact_json["next_exploration_tasks"]
    assert artifact_json["research_problem_reframe"]["research_question"]
    assert artifact_json["novelty_gap_map"]["gaps"]
    assert artifact_json["method_transfer_candidates"]
    assert len(artifact_json["invention_hypotheses"]) >= 3
    assert len(artifact_json["experiment_blueprints"]) >= 2
    assert artifact_json["implementation_architecture"]["build_path"]
    assert artifact_json["personal_research_fit"]["why_it_matters_for_user"]
    assert artifact_json["failure_modes"]
    assert artifact_json["next_build_tasks"]
    assert "source_grounding" in quality_json["scores"]
    assert "insight_mining" in quality_json["scores"]
    assert "innovation_potential" in quality_json["scores"]
    assert "experiment_specificity" in quality_json["scores"]
    assert "personal_research_fit" in quality_json["scores"]
    assert "method_transfer_quality" in quality_json["scores"]
    assert "falsifiability" in quality_json["scores"]
    assert hypothesis_count >= 1
    assert exploration_task_count >= 1
    assert record_task_row is not None
    record_task_payload = json.loads(record_task_row["task_json"])
    assert record_task_row["task_type"] == "record_specific_deepening"
    assert record_task_row["priority"] == "p0"
    assert record_task_payload["source"] == f"record_insight:{norm_id}"
    assert record_task_payload["source_record_id"] == norm_id
    assert record_task_payload["source_record_title"] == "Agent workflow benchmark with visible artifacts"
    assert record_task_payload["origin_run_id"] == "deep_test"
    assert record_task_payload["source_analysis_artifact_id"]
    assert idea_count >= 1
    assert blueprint_count >= 2
    assert method_pattern_count >= 1
    assert finding_count >= 2
    assert forecast_count >= 1
    assert (tmp_path / "analysis").exists()


def test_daily_heavy_reads_publication_fulltext_chunks_into_analysis_artifact(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        _accepted_live_daily_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _raw_id, norm_id = _seed_scored_event(conn, tmp_path, with_document=False)
        now = utc_now()
        paper_url = "https://example.org/papers/deontic-runtime"
        conn.execute(
            """
            INSERT INTO publications
              (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES
              ('pub_deontic_runtime', 'entity_deontic_runtime', 'Deontic Runtime for AI Agent Tool Use',
               ?, 'https://example.org/papers/deontic-runtime.pdf', 'Agent Systems', '2026-06-01T00:00:00Z',
               NULL, NULL, ?)
            """,
            (
                paper_url,
                json.dumps({"fixture": True, "topic": "deontic runtime"}, ensure_ascii=False),
            ),
        )
        conn.execute(
            """
            INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
            VALUES (?, 'pub_deontic_runtime', 'publication', 0.95, 'fixture publication link')
            """,
            (norm_id,),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, original_artifact_id, original_path, raw_json,
               created_at, updated_at)
            VALUES
              ('doc_deontic_runtime', NULL, NULL, ?, 'Deontic Runtime for AI Agent Tool Use',
               'paper_fulltext', 'public', 'private_review_required', 'publication_fulltext_fixture',
               NULL, NULL, ?, ?, ?)
            """,
            (
                paper_url,
                json.dumps({"fixture": True, "attached_to": "publication"}, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
            VALUES
              ('chunk_deontic_runtime_0', 'doc_deontic_runtime', 0, '[]', ?, 0, NULL, '{}', ?)
            """,
            (
                (
                    "The paper introduces a deontic runtime policy layer for AI agents. "
                    "It models permissions, prohibitions, obligations, audit trails, and conflict resolution "
                    "for tool invocation, data manipulation, and software installation. "
                    "The evaluation compares plain access control baselines with deontic runtime enforcement, "
                    "tracking violation rate, false block rate, and policy conflict recovery."
                ),
                now,
            ),
        )
        build_candidate_queue(conn)
        score_candidates(conn, run_id="paper_chunk_test", limit=100)
        assign_topics_and_backfill(conn, run_id="paper_chunk_test", artifact_dir=tmp_path)
        run_research_invention(conn, run_id="paper_chunk_test", artifact_dir=tmp_path, top_clusters=3)
        _compile_topic_bound_blocked_experiment_closures(
            conn,
            run_id="paper_chunk_test",
            artifact_dir=tmp_path,
        )

        analysis = run_daily_heavy_analysis(
            conn,
            run_id="paper_chunk_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT artifact_json, quality_json
            FROM analysis_artifacts
            WHERE topic_id IN ('topic_agent_runtime', 'topic_research_workflow')
            LIMIT 1
            """
        ).fetchone()

    assert analysis["analysis_artifact_count"] >= 1
    assert row is not None
    artifact = json.loads(row["artifact_json"])
    quality = json.loads(row["quality_json"])
    source_chunks = artifact["source_document_context"]["chunks"]
    assert any(chunk["chunk_id"] == "chunk_deontic_runtime_0" for chunk in source_chunks)
    assert any(chunk.get("publication_id") == "pub_deontic_runtime" for chunk in source_chunks)
    walkthrough = next(
        item for item in artifact["paper_walkthroughs"] if item["title"] == "Deontic Runtime for AI Agent Tool Use"
    )
    assert walkthrough["source_document_chunk_count"] == 1
    walkthrough_text = json.dumps(walkthrough, ensure_ascii=False)
    assert "deontic runtime policy layer" in walkthrough_text
    assert "tool invocation" in walkthrough_text
    assert "access control" in walkthrough_text
    assert "violation rate" in walkthrough_text
    assert artifact["paper_lineage"]["source_document_chunks"]
    assert "deontic runtime policy layer" in artifact["paper_lineage"]["lineage_summary"]
    assert "violation rate" in artifact["reproduction_plan"]["evaluation_metric"]
    assert quality["scores"]["document_grounding"] >= 0.7


def test_daily_heavy_dedupes_record_specific_tasks_across_topics(tmp_path: Path) -> None:
    artifact = {
        "topic_id": "topic_ai_capital",
        "topic_title": "AI Capital",
        "source_links": [{"url": "https://example.com/nvda"}],
        "source_document_context": {"chunk_count": 1},
        "qa_findings": {"rubric": {"scores": {}, "blockers": []}},
        "record_insights": {
            "norm_nvda": {
                "normalized_event_id": "norm_nvda",
                "title": "NVIDIA",
                "source_url": "https://example.com/nvda",
                "research_problem_reframe": {
                    "research_question": "Does the market move reveal an AI infrastructure constraint?"
                },
                "next_exploration_tasks": [
                    {
                        "task_type": "record_specific_deepening",
                        "query": "NVIDIA AI infrastructure catalyst earnings capex orders supply chain rates valuation policy",
                        "rationale": "Backfill this exact record.",
                        "status": "candidate",
                    }
                ],
            }
        },
    }
    with _conn(tmp_path) as conn:
        _persist_generated_exploration_backlog(
            conn,
            run_id="record_dedupe_test",
            topic_id="topic_ai_capital",
            analysis_run_id="analysis_dedupe",
            analysis_artifact_id="artifact_capital",
            artifact=artifact,
        )
        _persist_generated_exploration_backlog(
            conn,
            run_id="record_dedupe_test",
            topic_id="topic_ai_infra",
            analysis_run_id="analysis_dedupe",
            analysis_artifact_id="artifact_infra",
            artifact={**artifact, "topic_id": "topic_ai_infra", "topic_title": "AI Infra"},
        )
        active_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM exploration_tasks
            WHERE task_type = 'record_specific_deepening'
              AND query = 'NVIDIA AI infrastructure catalyst earnings capex orders supply chain rates valuation policy'
              AND json_extract(task_json, '$.source_record_id') = 'norm_nvda'
              AND status NOT IN ('rejected', 'completed', 'running')
            """
        ).fetchone()[0]
        total_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM exploration_tasks
            WHERE task_type = 'record_specific_deepening'
              AND query = 'NVIDIA AI infrastructure catalyst earnings capex orders supply chain rates valuation policy'
              AND json_extract(task_json, '$.source_record_id') = 'norm_nvda'
            """
        ).fetchone()[0]

    assert active_count == 1
    assert total_count == 1


def test_daily_heavy_people_graph_uses_entity_edges_when_person_edges_are_missing(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _raw_id, norm_id = _seed_scored_event(conn, tmp_path, with_document=True)
        now = utc_now()
        conn.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority, trust_score, raw_json, created_at, updated_at)
            VALUES (?, 'person', ?, ?, 'candidate', 'p1', 70, '{}', ?, ?)
            """,
            ("entity_person_researcher_a", "Researcher A", "https://example.com/researcher-a", now, now),
        )
        conn.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority, trust_score, raw_json, created_at, updated_at)
            VALUES (?, 'publication', ?, ?, 'candidate', 'p1', 80, '{}', ?, ?)
            """,
            ("entity_pub_agent_workflow", "Agent Workflow Benchmark", "https://arxiv.org/abs/2606.00001", now, now),
        )
        conn.execute(
            """
            INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
            VALUES (?, 'entity_person_researcher_a', 'author', 0.9, ?)
            """,
            (norm_id, json.dumps({"fixture": True}, ensure_ascii=False)),
        )
        conn.execute(
            """
            INSERT INTO entity_edges
              (id, from_entity_id, to_entity_id, edge_type, confidence, evidence_url, evidence_event_id,
               raw_json, first_seen_at, last_seen_at)
            VALUES (
              'edge_researcher_authored_paper',
              'entity_person_researcher_a',
              'entity_pub_agent_workflow',
              'authored',
              0.82,
              'https://arxiv.org/abs/2606.00001',
              NULL,
              '{}',
              ?,
              ?
            )
            """,
            (now, now),
        )
        conn.commit()

        ensure_source_documents(conn, run_id="entity_edge_graph_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="entity_edge_graph_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="entity_edge_graph_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="entity_edge_graph_test", artifact_dir=tmp_path, top_clusters=3)
        run_daily_heavy_analysis(
            conn,
            run_id="entity_edge_graph_test",
            artifact_dir=tmp_path,
            top_clusters=3,
        )
        row = conn.execute(
            """
            SELECT artifact_json
            FROM analysis_artifacts
            WHERE topic_id = 'topic_agent_runtime'
            LIMIT 1
            """
        ).fetchone()

    assert row is not None
    artifact = json.loads(row["artifact_json"])
    people_notes = artifact["people_graph_notes"]
    assert people_notes["edge_count"] >= 1
    assert "Researcher A --authored--> Agent Workflow Benchmark" in people_notes["edge_examples"]
    assert "0 graph edges" not in people_notes["summary"]


def test_daily_heavy_generates_quality_gap_tasks_for_missing_source_documents(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=False)
        assign_topics_and_backfill(conn, run_id="quality_gap_task_test", artifact_dir=tmp_path)

        result = run_daily_heavy_analysis(
            conn,
            run_id="quality_gap_task_test",
            artifact_dir=tmp_path,
            top_clusters=3,
        )
        rows = conn.execute(
            """
            SELECT task_type, status, priority, query, rationale, task_json
            FROM exploration_tasks
            WHERE json_extract(task_json, '$.generated_by') = 'daily_heavy_quality_gap'
            ORDER BY task_type
            """
        ).fetchall()

    task_types = {str(row["task_type"]) for row in rows}
    assert result["blocked_topic_count"] >= 1
    assert result["generated_exploration_task_count"] >= 1
    assert "source_document_backfill" in task_types
    source_task = next(row for row in rows if row["task_type"] == "source_document_backfill")
    payload = json.loads(source_task["task_json"])
    assert source_task["status"] == "candidate"
    assert source_task["priority"] == "p0"
    assert payload["origin_run_id"] == "quality_gap_task_test"
    assert "source_documents" in payload["required_evidence"]
    assert "formal report reads chunks before rendering" in payload["success_criteria"]


def test_quality_gap_sync_rejects_stale_tasks(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        now = utc_now()
        stale_payload = {
            "generated_by": "daily_heavy_quality_gap",
            "task_type": "finance_policy_backfill",
            "query": "Formal Reasoning earnings capex guidance rates tax Section 174 layoffs shareholder supply chain AI infrastructure",
        }
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (
              'stale_finance_task',
              'topic_formal_reasoning',
              NULL,
              'finance_policy_backfill',
              'candidate',
              'p1',
              'public',
              ?,
              'old noisy finance task',
              ?,
              ?,
              ?
            )
            """,
            (stale_payload["query"], json.dumps(stale_payload, ensure_ascii=False), now, now),
        )
        artifact = {
            "topic_id": "topic_formal_reasoning",
            "topic_title": "Formal Reasoning",
            "source_links": [{"url": "https://example.com/reasoning"}],
            "source_document_context": {"chunk_count": 3},
            "paper_walkthroughs": [{"title": "A proof search paper"}],
            "people_graph_notes": {"edge_count": 3},
            "finance_policy_links": {"market_snapshots": [], "policy_terms": [], "catalyst_chain": []},
            "qa_findings": {
                "rubric": {
                    "scores": {
                        "document_grounding": 0.9,
                        "paper_walkthrough": 0.9,
                        "graph_linkage": 0.9,
                        "cross_domain_connection": 0.2,
                        "innovation_potential": 0.9,
                        "experiment_specificity": 0.9,
                        "method_transfer_quality": 0.9,
                        "forecast_specificity": 0.9,
                    },
                    "blockers": [],
                }
            },
        }

        created = _persist_generated_exploration_backlog(
            conn,
            run_id="quality_gap_sync_test",
            topic_id="topic_formal_reasoning",
            analysis_run_id="analysis_stale_test",
            analysis_artifact_id="artifact_stale_test",
            artifact=artifact,
        )
        row = conn.execute(
            "SELECT status, rationale FROM exploration_tasks WHERE id = 'stale_finance_task'"
        ).fetchone()

    assert created == 0
    assert row["status"] == "rejected"
    assert "no longer requires" in row["rationale"]


def test_daily_heavy_dynamic_mode_records_expert_lens_depth_result(tmp_path: Path, monkeypatch) -> None:
    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        payload = dict(kwargs.get("fallback") or {})
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "pass",
            "iteration_id": "daily_expert_lens_test_best",
            "overall_score": 9.72,
            "average_score": 9.86,
            "state_path": str(tmp_path / "missing-state-ok.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="dynamic_depth_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="dynamic_depth_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="dynamic_depth_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="dynamic_depth_test", artifact_dir=tmp_path, top_clusters=3)

        result = run_daily_heavy_analysis(
            conn,
            run_id="dynamic_depth_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        row = conn.execute("SELECT artifact_json, quality_json FROM analysis_artifacts LIMIT 1").fetchone()

    assert result["expert_lens_depth_required"] is True
    assert result["expert_lens_depth_count"] >= 1
    assert result["expert_lens_depth_pass_count"] >= 1
    artifact = json.loads(row["artifact_json"])
    quality = json.loads(row["quality_json"])
    assert artifact["expert_lens_depth"]["status"] == "pass"
    assert quality["scores"]["expert_lens_depth"] >= 0.95
    assert "expert_lens_depth_below_9_5" not in quality["blockers"]


def test_daily_heavy_dynamic_mode_refines_record_insights_with_ai(tmp_path: Path, monkeypatch) -> None:
    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        fallback = dict(kwargs.get("fallback") or {})
        if kwargs.get("agent_id") == "record_research_invention_agent":
            return {
                **fallback,
                "reader_brief": {
                    "language": "zh-CN",
                    "core_judgment": "这条记录不是一个普通更新，而是在测试 record-level 原文读取能否阻止日报滑回模板化摘要。",
                    "event_background": "原文证据要求先读取本条记录自己的 chunks，再生成机制、实验和下一轮探索任务。",
                    "mechanism_walkthrough": "机制是把 source chunks 绑定到 normalized_event_id，然后让 AI 只围绕这条记录生成研究问题和实验蓝图。",
                    "research_opportunity": "可以把它做成 report QA 的可证伪问题：record grounding 是否降低 topic drift。",
                    "experiment_path": "先构造 topic-only 和 record-grounded 两个 renderer 输出，比较 topic mismatch rate。",
                    "personal_action_path": "把这个评测接到 GetInformation 的报告验收里，失败时自动回到 exploration task。",
                    "uncertainty_watchpoints": ["需要更多不同主题 fixture 验证。"],
                },
                "mechanism_explanation": "AI-refined mechanism: the exact record changes the research workflow by forcing source-grounded artifacts before rendering.",
                "research_problem_reframe": {
                    "domain": "research workflow",
                    "research_question": "Can record-level source grounding prevent topic-level template drift in private research reports?",
                    "why_this_is_research": "It creates a measurable report-quality and grounding problem.",
                },
                "novelty_gap_map": {
                    "gaps": ["Topic-level synthesis can overwrite record-specific mechanisms."],
                    "ignored_variables": ["record chunk specificity", "renderer drift"],
                },
                "method_transfer_candidates": [
                    {
                        "source_domain": "research workflow",
                        "target_domain": "report QA",
                        "how_to_try": "Compare topic-only rendering with record-grounded rendering.",
                        "first_metric": "topic mismatch rate",
                    }
                ],
                "invention_hypotheses": [
                    {
                        "title": "Record grounding reduces topic drift",
                        "claim": "Reports will contain fewer mismatched mechanisms when each card reads record-specific chunks.",
                        "layer": "inference",
                        "confidence": 0.72,
                        "evidence_ids": ["norm_agent"],
                    }
                ],
                "experiment_blueprints": [
                    {
                        "tier": "smoke_test",
                        "title": "Record-vs-topic rendering drift test",
                        "dataset": "paired report fixtures",
                        "evaluation_metric": "topic mismatch rate",
                        "minimal_experiment": "Render the same record with topic-only and record-level artifacts.",
                        "falsification_criteria": "No drift reduction versus baseline.",
                    }
                ],
                "failure_modes": [{"mode": "ai_overwrite", "description": "The AI may replace grounded detail with generic prose."}],
                "next_exploration_tasks": [
                    {
                        "task_type": "record_specific_deepening",
                        "query": "record grounding report QA topic mismatch benchmark",
                        "rationale": "Measure whether the record-level harness reduces mismatch.",
                        "status": "candidate",
                    }
                ],
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        payload = fallback
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "pass",
            "iteration_id": "record_refine_expert_depth_best",
            "overall_score": 9.72,
            "average_score": 9.86,
            "state_path": str(tmp_path / "missing-state-ok.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    with _conn(tmp_path) as conn:
        _raw_id, norm_id = _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="record_refine_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="record_refine_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="record_refine_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="record_refine_test", artifact_dir=tmp_path, top_clusters=3)

        run_daily_heavy_analysis(
            conn,
            run_id="record_refine_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        row = conn.execute("SELECT artifact_json FROM analysis_artifacts LIMIT 1").fetchone()

    artifact = json.loads(row["artifact_json"])
    insight = artifact["record_insights"][norm_id]
    assert artifact["record_insight_generation"]["ai_refinement_enabled"] is True
    assert artifact["record_insight_generation"]["refined_count"] >= 1
    assert insight["_ai"]["status"] == "pass"
    assert insight["reader_brief"]["core_judgment"].startswith("这条记录不是一个普通更新")
    assert "AI-refined mechanism" in insight["mechanism_explanation"]
    assert "record-level source grounding" in insight["research_problem_reframe"]["research_question"]
    assert insight["experiment_blueprints"][0]["title"] == "Record-vs-topic rendering drift test"


def test_record_insight_contract_requires_executable_next_build_tasks() -> None:
    task_shape = _record_insight_contract()["properties"]["next_build_tasks"][0]

    assert task_shape["implementation"]
    assert task_shape["validation"]
    assert task_shape["acceptance_criteria"]
    assert task_shape["expected_artifact"]


def test_record_insight_contract_exposes_experiment_coherence_fields() -> None:
    contract = _record_insight_contract()["properties"]
    hypothesis = contract["invention_hypotheses"][0]
    blueprint = contract["experiment_blueprints"][0]

    assert hypothesis["hypothesis_id"]
    assert blueprint["experiment_id"]
    assert blueprint["target_hypothesis_ids"]
    assert blueprint["research_question_alignment"]


def test_record_insight_contract_requires_a_source_grounded_reader_dossier() -> None:
    contract = _record_insight_contract()
    required = set(contract["required_fields"])

    assert {
        "record_insight_contract_version",
        "source_provenance",
        "evidence_quotes",
        "source_figures",
        "people_institution_lineage",
        "field_map",
    } <= required
    provenance = contract["properties"]["source_provenance"]
    assert provenance["publisher"]
    assert provenance["published_at"]
    assert provenance["primary_source_url"]
    quote = contract["properties"]["evidence_quotes"][0]
    assert quote["quote"]
    assert quote["source_url"]
    assert quote["locator"]
    relation = contract["properties"]["people_institution_lineage"]["relations"][0]
    assert relation["source_entity"]
    assert relation["target_entity"]
    assert relation["relation_type"]
    assert relation["evidence_ids"]


def test_record_ai_context_keeps_the_full_bounded_source_record(
    monkeypatch,
) -> None:
    monkeypatch.delenv("GETINFO_DAILY_HEAVY_RECORD_AI_MAX_CHUNKS", raising=False)
    monkeypatch.delenv("GETINFO_DAILY_HEAVY_RECORD_AI_CHUNK_CHARS", raising=False)
    signal = {
        "normalized_event_id": "norm_dossier",
        "title": "AI as a Scientific Collaborator",
        "url": "https://example.com/report",
    }
    context = {
        "source_documents": [
            {
                "normalized_event_id": "norm_dossier",
                "chunk_id": f"chunk_{index}",
                "document_id": "doc_report",
                "title": signal["title"],
                "source_url": signal["url"],
                "chunk_index": index,
                "chunk_text": (f"Section {index} evidence. " + ("grounded detail " * 120)),
                "evidence_ids": ["norm_dossier", f"chunk_{index}"],
                "quality": {"status": "usable"},
            }
            for index in range(8)
        ]
    }

    chunks = _record_source_chunks_for_ai(signal, context)

    assert len(chunks) == 8
    assert all(len(chunk["text"]) > 850 for chunk in chunks)
    assert {chunk["chunk_id"] for chunk in chunks} == {
        f"chunk_{index}" for index in range(8)
    }


def test_deterministic_record_build_tasks_are_backlog_ready() -> None:
    tasks = _record_next_build_tasks(
        "Record-grounded retrieval",
        {
            "domain": "research harness",
            "dataset": "paired source-chunk fixtures",
            "metric": "evidence mismatch rate",
            "experiment_title": "Grounding smoke test",
        },
    )

    assert len(tasks) == 3
    for task in tasks:
        assert task["implementation"]
        assert task["validation"]
        assert task["acceptance_criteria"]
        assert task["expected_artifact"]


def test_record_refinement_splits_large_record_sets_into_bounded_ai_batches(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        records = kwargs["evidence_pack"]["records"]
        return {
            "record_insights": [
                {
                    "normalized_event_id": record["record"]["normalized_event_id"],
                    "reader_brief": {
                        "language": "zh-CN",
                        "core_judgment": f"批量精炼 {record['record']['title']} 的研究判断。",
                        "event_background": "每条记录只读取绑定到自身 normalized_event_id 的原文 chunks。",
                        "mechanism_walkthrough": "批量调用共享一次模型预算，但记录之间保持独立的证据边界。",
                        "research_opportunity": "测试批量研究能否降低串行超时，同时保留逐条研究深度。",
                        "experiment_path": "比较逐条串行与批量模式的总时长、证据错配率和 critic 通过率。",
                        "personal_action_path": "先在 Golden Dossier 上运行，再扩展到每日 Top records。",
                        "uncertainty_watchpoints": ["需要验证批量规模上升后是否发生跨记录污染。"],
                    },
                    "mechanism_explanation": (
                        "The batch shares one provider request while every output is keyed by the exact "
                        "normalized event and remains grounded in that record's own document chunks."
                    ),
                    "research_problem_reframe": {
                        "domain": "research harness",
                        "research_question": "Can bounded batch refinement preserve record grounding while avoiding serial provider timeouts?",
                        "why_this_is_research": "It exposes measurable latency, evidence-drift, and semantic-quality tradeoffs.",
                    },
                    "novelty_gap_map": {
                        "gaps": ["Serial refinement has no topic-level wall-clock bound."],
                        "ignored_variables": ["batch size", "cross-record evidence leakage"],
                    },
                    "method_transfer_candidates": [
                        {
                            "source_domain": "research harness",
                            "target_domain": "daily report generation",
                            "how_to_try": "Batch the top records and compare evidence bindings against isolated calls.",
                            "first_metric": "evidence mismatch rate",
                        }
                    ],
                    "invention_hypotheses": [
                        {
                            "title": "Bounded batching removes serial timeout amplification",
                            "claim": "One bounded request will reduce worst-case latency without increasing evidence mismatch.",
                            "layer": "inference",
                            "confidence": 0.7,
                            "evidence_ids": [record["record"]["normalized_event_id"]],
                        }
                    ],
                    "experiment_blueprints": [
                        {
                            "tier": "smoke_test",
                            "title": "Batch versus serial record refinement",
                            "dataset": "paired record fixtures",
                            "evaluation_metric": "latency and evidence mismatch rate",
                            "minimal_experiment": "Run both modes on the same three records.",
                            "falsification_criteria": "Batch mode drifts across records or is not faster.",
                        }
                    ],
                    "implementation_architecture": {
                        "build_path": ["Select records", "bind chunks", "call once", "validate exact IDs"],
                        "components": ["selector", "batch contract", "merger"],
                    },
                    "personal_research_fit": {
                        "why_it_matters_for_user": "It keeps the private research pipeline deep without allowing one provider outage to consume the entire daily run.",
                        "study_path": ["bounded orchestration", "evidence-scoped batching"],
                    },
                    "failure_modes": [{"mode": "cross_record_drift", "description": "One record borrows another record's mechanism."}],
                    "next_build_tasks": [{"task_type": "system_build", "title": "Add batch-level latency telemetry", "status": "candidate"}],
                    "next_exploration_tasks": [
                        {
                            "task_type": "record_specific_deepening",
                            "query": "evidence scoped LLM batch generation evaluation",
                            "rationale": "Measure whether larger batches increase cross-record contamination.",
                            "status": "candidate",
                        }
                    ],
                }
                for record in records
            ],
            "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            "_quality": {"status": "pass", "semantic_status": "pass"},
        }

    monkeypatch.setenv("GETINFO_DAILY_HEAVY_RECORD_AI_BATCH_SIZE", "2")
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    insights = {
        f"norm_{index}": {
            **next(iter(_record_insights({"signals": [{"normalized_event_id": f"norm_{index}", "title": f"Record {index}", "url": f"https://example.com/{index}"}], "source_document_context": {"chunks": []}}).values())),
            "normalized_event_id": f"norm_{index}",
        }
        for index in range(3)
    }
    context = {
        "signals": [
            {
                "normalized_event_id": f"norm_{index}",
                "title": f"Record {index}",
                "url": f"https://example.com/{index}",
                "source_type": "research_blog",
            }
            for index in range(3)
        ],
        "source_document_context": {"chunks": []},
    }

    refined = _refine_record_insights_with_ai(
        topic={"id": "topic_batch", "title": "Batch research"},
        context=context,
        insights=insights,
        artifact_dir=tmp_path,
        run_id="batch_refinement_test",
        ai_mode="dynamic",
        max_records=3,
    )

    assert len(calls) == 2
    assert all(call["max_attempts"] == 3 for call in calls)
    record_task = calls[0]["task"]
    assert "Never create a self-relation" in record_task
    assert "Do not emit a hypothesis unless" in record_task
    assert "Omit an entity rather than inventing an official URL" in record_task
    assert "issuing organization only when the record chunks explicitly support it" in record_task
    assert [
        [item["record"]["normalized_event_id"] for item in call["evidence_pack"]["records"]]
        for call in calls
    ] == [["norm_0", "norm_1"], ["norm_2"]]
    assert all(item["_generation"]["status"] == "pass" for item in refined.values())
    assert all(item["_ai"]["status"] == "pass" for item in refined.values())


def test_record_refinement_provider_failure_does_not_fan_out_per_record(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls = 0

    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "fallback", "error_type": "timeout"},
            "_quality": {"status": "fail", "semantic_status": "not_run"},
        }

    monkeypatch.setenv("GETINFO_DAILY_HEAVY_RECORD_AI_BATCH_SIZE", "2")
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    context = {
        "signals": [
            {
                "normalized_event_id": f"norm_{index}",
                "title": f"Record {index}",
                "url": f"https://example.com/{index}",
                "source_type": "research_blog",
            }
            for index in range(6)
        ],
        "source_document_context": {"chunks": []},
    }
    insights = _record_insights(context)

    refined = _refine_record_insights_with_ai(
        topic={"id": "topic_timeout", "title": "Timeout containment"},
        context=context,
        insights=insights,
        artifact_dir=tmp_path,
        run_id="batch_timeout_test",
        ai_mode="dynamic",
        max_records=6,
    )

    assert calls == 1
    assert all(item["_generation"]["status"] == "needs_repair" for item in refined.values())


def test_record_batch_candidates_reject_cross_record_evidence_borrowing() -> None:
    payload = {
        "record_insights": [
            {
                "normalized_event_id": "norm_a",
                "invention_hypotheses": [
                    {
                        "claim": "Record A incorrectly borrows record B.",
                        "evidence_ids": ["norm_a", "norm_b"],
                    }
                ],
            },
            {
                "normalized_event_id": "norm_b",
                "invention_hypotheses": [
                    {
                        "claim": "Record B uses only its own evidence.",
                        "evidence_ids": ["norm_b"],
                    }
                ],
            },
        ]
    }

    candidates = _record_batch_candidates(
        payload,
        selected_ids=["norm_a", "norm_b"],
    )

    assert set(candidates) == {"norm_b"}


def test_publication_fulltext_backfill_reflows_into_formal_daily_card(
    tmp_path: Path,
    monkeypatch,
) -> None:
    paper_title = "Deontic Policies for Runtime Governance of Agentic AI Systems"
    paper_url = "https://arxiv.org/abs/2606.19464"
    pdf_url = "https://arxiv.org/pdf/2606.19464"
    published_at = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    paper_text = (
        "Abstract. Autonomous agentic AI systems driven by Large Language Models introduce governance challenges "
        "because agents can invoke tools, manipulate data, install software, and coordinate with peer agents. "
        "Introduction. Current access-control systems are too shallow for long-running tool-using agents. "
        "Method. The paper proposes a deontic runtime policy layer that represents permissions, prohibitions, "
        "obligations, conflict handling, and audit traces at the action boundary. "
        "Architecture. The runtime extracts subject-action-resource triples, evaluates Rei-encoded policies, "
        "and applies the permitted, prohibited, or obliged outcome before the tool call proceeds. "
        "Evaluation. The examples compare compliant actions, prohibited tool-use actions, missing-audit obligations, "
        "and policy-conflict cases against a plain access-control baseline. "
        "Results. The runtime exposes false blocks, missed violations, and conflict-resolution failures as measurable "
        "failure modes. Limitations. Broader deployments, adversarial policy conflicts, and open reproduction code "
        "are still needed."
    ) * 4

    def fake_fetch_publication_text(method: str, url: str) -> tuple[str, dict[str, object]]:
        assert method == "arxiv_pdf_fulltext"
        assert url == pdf_url
        return paper_text, {"bytes": len(paper_text), "extractor": "fixture"}

    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        fallback = dict(kwargs.get("fallback") or {})
        if kwargs.get("agent_id") == "record_research_invention_agent":
            return {
                **fallback,
                "reader_brief": {
                    "language": "zh-CN",
                    "core_judgment": "这篇论文真正值得进入日报正文，是因为它把 agent 治理从抽象原则推进到工具调用边界上的可执行 runtime policy。",
                    "event_background": "原文描述的背景是：LLM agent 已经能调用工具、操作数据、安装软件、协同其他 agent，传统 access control 难以表达 obligation、prohibition 和 conflict handling。",
                    "mechanism_walkthrough": "核心机制是把每次 tool call 转成 subject-action-resource triple，再用 deontic policy 判断 permission、prohibition、obligation 和 audit requirement，最后在执行前允许、阻止或附加义务。",
                    "research_opportunity": "研究机会是构造一个 agent governance benchmark，比较 no-policy、ACL-only 和 deontic runtime 三种方案在违规拦截、误拦截、义务完成和审计完整性上的差异。",
                    "experiment_path": "第一步实验可以只包两类 GetInformation 动作：私有源导入和报告导出；用 20 个工具调用 fixture 测试 deny、allow、obligation、conflict 四种情况。",
                    "personal_action_path": "把它落到你的系统里，就是先实现一个极小 policy wrapper，保护知乎/X 私有 capsule、VPS 同步和 StudyOS 导出，再把指标写入 experiment_runs。",
                    "uncertainty_watchpoints": [
                        "论文是否有公开代码或可复现 policy fixture。",
                        "deontic runtime 会不会带来过多 false blocks。",
                        "policy conflict resolution 是否能覆盖真实 agent 工作流。",
                    ],
                },
                "mechanism_explanation": (
                    "The exact paper turns agent governance into an executable runtime mechanism: every tool call "
                    "is translated into a subject-action-resource triple, checked against deontic permissions, "
                    "prohibitions, obligations, conflict rules, and audit requirements, then allowed, blocked, "
                    "or annotated before execution."
                ),
                "research_problem_reframe": {
                    "domain": "agent runtime governance",
                    "research_question": "Can deontic runtime policies make tool-using agents measurably safer than static access control?",
                    "why_this_is_research": "It creates a falsifiable comparison between no runtime, ACL-only runtime, and deontic action-boundary governance.",
                },
                "novelty_gap_map": {
                    "gaps": [
                        "Most agent governance discussions do not evaluate obligation handling and policy conflict resolution as separate measurable variables.",
                        "The paper still needs a public benchmark with compliant actions, prohibited actions, audit obligations, and conflict cases.",
                    ],
                    "ignored_variables": ["false blocks", "missed violations", "policy conflict severity", "audit completeness"],
                },
                "method_transfer_candidates": [
                    {
                        "source_domain": "agent runtime governance",
                        "target_domain": "GetInformation tool-use contracts",
                        "how_to_try": "Wrap one collector and one report writer with subject-action-resource policy checks and compare failures against the current unrestricted path.",
                        "first_metric": "blocked unsafe action rate, false block rate, and missing-audit rate",
                    }
                ],
                "invention_hypotheses": [
                    {
                        "title": "Deontic action-boundary checks reduce silent unsafe tool use.",
                        "claim": "A runtime that enforces permissions, prohibitions, and obligations at each tool call will reduce missing-audit and prohibited-action failures versus static ACLs.",
                        "layer": "inference",
                        "confidence": 0.7,
                        "evidence_ids": ["norm_policy_paper"],
                    }
                ],
                "experiment_blueprints": [
                    {
                        "tier": "smoke_test",
                        "title": "Agent policy runtime smoke test",
                        "dataset": "Twenty tool-use tasks: allowed collection, prohibited private-source export, missing audit log, and conflicting policy cases.",
                        "evaluation_metric": "violation block rate, false block rate, obligation completion, and audit completeness",
                        "minimal_experiment": "Implement a small policy wrapper around two GetInformation actions and compare ACL-only, no-policy, and deontic-policy variants.",
                        "falsification_criteria": "If deontic runtime does not reduce missing audits or prohibited actions without excessive false blocks, do not promote it.",
                    }
                ],
                "implementation_architecture": {
                    "build_path": [
                        "Define subject-action-resource triples for collectors, private-source import, report generation, and StudyOS export.",
                        "Write a tiny policy table with allow, deny, obligation, and conflict-priority rules.",
                        "Run the policy wrapper against a fixed tool-use fixture and save audit traces.",
                    ],
                    "components": ["policy schema", "action extractor", "policy evaluator", "audit logger", "metric evaluator"],
                },
                "personal_research_fit": {
                    "why_it_matters_for_user": (
                        "This paper can directly become a GetInformation experiment: make private-source handling, "
                        "VPS export, and report publication obey explicit runtime policy instead of relying on informal prompts."
                    ),
                    "study_path": ["deontic logic", "runtime policy enforcement", "agent tool governance", "audit trace evaluation"],
                },
                "failure_modes": [
                    {"mode": "policy_conflict_loop", "description": "Conflicting obligations may block useful work without a priority rule."},
                    {"mode": "audit_theater", "description": "Logs may exist but fail to capture the actual unsafe action boundary."},
                ],
                "next_build_tasks": [
                    {"task_type": "system_build", "title": "Prototype a deontic policy wrapper for GetInformation collectors", "status": "candidate"}
                ],
                "next_exploration_tasks": [
                    {
                        "task_type": "paper_lineage_search",
                        "query": "deontic policy runtime governance agentic AI Rei policy tool use benchmark",
                        "rationale": "Find prior policy engines, code, and benchmark cases before treating this as a reusable architecture.",
                        "status": "candidate",
                    }
                ],
                "_ai": {"status": "pass", "provider": "fixture", "model": "xhigh-fixture"},
                "_quality": {"status": "pass", "semantic_status": "pass", "semantic_score": 0.91},
            }
        payload = dict(fallback)
        if kwargs.get("agent_id") == "synthesis_forecast_agent":
            evidence_pack = kwargs.get("evidence_pack") or {}
            evidence_ids = [
                evidence_id
                for chunk in evidence_pack.get("document_chunks", [])
                for evidence_id in chunk.get("evidence_ids", [])
            ]
            if not evidence_ids:
                evidence_ids = [
                    str(signal.get("normalized_event_id") or "")
                    for signal in evidence_pack.get("signals", [])
                    if str(signal.get("normalized_event_id") or "").strip()
                ]
            payload["forecasts"] = [
                {
                    "forecast_text": "A public agent-policy benchmark will compare action-boundary governance against static ACLs.",
                    "horizon": "30-90d",
                    "trigger_conditions": ["an independent benchmark or implementation repository is published"],
                    "disconfirming_conditions": ["no measurable reduction in violations or audit gaps under a frozen workload"],
                    "evidence_ids": evidence_ids[:1],
                    "uncertainty": "medium",
                    "confidence": 0.64,
                }
            ]
        payload["_ai"] = {"status": "pass", "provider": "fixture", "model": "xhigh-fixture"}
        payload["_quality"] = {"status": "pass", "semantic_status": "pass", "semantic_score": 0.86}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "pass",
            "iteration_id": "publication_fulltext_formal_daily_best",
            "overall_score": 9.7,
            "average_score": 9.8,
            "state_path": str(tmp_path / "missing-state-ok.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.document_grounding._fetch_publication_text", fake_fetch_publication_text)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_arxiv_fixture",
            name="arXiv",
            source_type="paper_index",
            platform="arxiv",
            collector="fixture",
            status="probation",
            tier=1,
            raw={},
        )
        raw_id, norm_id = insert_raw_normalized_event(
            conn,
            source_id="src_arxiv_fixture",
            url=paper_url,
            title=paper_title,
            normalized={
                "title": paper_title,
                "summary": "A paper proposes runtime deontic policies for governing tool-using AI agents.",
                "section": "papers",
                "priority": "p0",
                "commentary_source": False,
                "source_type": "paper_index",
                "source_platform": "arxiv",
                "topic_ids": ["topic_agent_runtime", "topic_safety_runtime"],
                    "published_at": published_at,
                "fingerprint": paper_url,
            },
            raw_payload={"fixture": True},
            provenance={"collector": "fixture", "source_id": "src_arxiv_fixture"},
            canonical_url=paper_url,
            event_key=paper_url,
        )
        publication_id = "pub_arxiv_2606_19464"
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
                VALUES (?, NULL, ?, ?, ?, 'arXiv', ?, NULL, '2606.19464', ?)
            """,
            (
                publication_id,
                    paper_title,
                    paper_url,
                    pdf_url,
                    published_at,
                    json.dumps({"authors": ["Anupam Joshi", "Tim Finin", "Karuna Joshi", "Lalana Kagal"]}, ensure_ascii=False),
            ),
        )
        insert_event_entity(conn, event_id=norm_id, entity_id=publication_id, role="publication", evidence=paper_url)
        build_candidate_queue(conn)
        score_candidates(conn, run_id="publication_fulltext_formal_daily", limit=100)
        assign_topics_and_backfill(conn, run_id="publication_fulltext_formal_daily", artifact_dir=tmp_path)
        backfill = backfill_publication_fulltexts(
            conn,
            run_id="publication_fulltext_formal_daily",
            artifact_dir=tmp_path,
            limit=1,
        )
        run_research_expansion(conn, run_id="publication_fulltext_formal_daily", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="publication_fulltext_formal_daily", artifact_dir=tmp_path, top_clusters=3)
        _compile_topic_bound_blocked_experiment_closures(
            conn,
            run_id="publication_fulltext_formal_daily",
            artifact_dir=tmp_path,
        )
        run_daily_heavy_analysis(
            conn,
            run_id="publication_fulltext_formal_daily",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        report = build_report_family(
            conn,
            run_id="publication_fulltext_formal_daily",
            artifact_dir=tmp_path,
            project_root=Path.cwd(),
            products_path=Path.cwd() / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        artifact_row = conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE topic_id='topic_agent_runtime' LIMIT 1"
        ).fetchone()

    text = (Path(report["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    artifact = json.loads(artifact_row["artifact_json"])
    insight = artifact["record_insights"][norm_id]
    assert backfill["document_count"] == 1
    assert backfill["chunk_count"] >= 1
    assert insight["_generation"]["source"] == "live_ai_record_refinement"
    assert report["quality_gate"]["summary"]["analysisReadySignalCount"] >= 1
    assert "## Recent Signals" in text
    assert "Agent policy runtime smoke test" in text
    assert "subject-action-resource" in text
    assert "它把 agent 治理从抽象原则推进到工具调用边界上的可执行 runtime policy" in text
    assert "构造一个 agent governance benchmark" in text
    assert "私有源导入和报告导出" in text
    assert "invention hypothesis：" not in text
    assert "metric：" not in text
    assert "可验证假设" in text
    assert "评估指标" in text
    assert "#### 技术 / 论文 / 机制讲解" in text
    assert "暂未升格" not in text.split("## Recent Signals", 1)[1].split("## Topic Timelines", 1)[0]


def test_daily_heavy_dynamic_mode_uses_persisted_expert_corpus(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        payload = dict(kwargs.get("fallback") or {})
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        captured["expert_corpus_documents"] = kwargs.get("expert_corpus_documents") or []
        captured["idea_signatures"] = kwargs.get("idea_signatures") or []
        return {
            "status": "pass",
            "iteration_id": "daily_expert_lens_persisted_corpus_best",
            "overall_score": 9.7,
            "average_score": 9.8,
            "state_path": str(tmp_path / "missing-state-ok.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    persisted_doc = {
        "id": "expert_doc_persisted_marker",
        "document_id": "expert_doc_persisted_marker",
        "lens_id": "minimal_builder_systems_lens",
        "lens_ids": ["minimal_builder_systems_lens"],
        "source_person_id": "person_andrej_karpathy",
        "source_id": "src_persisted_expert_blog",
        "evidence_id": "src_persisted_expert_blog",
        "source_url": "https://example.test/expert/persisted",
        "document_type": "blog",
        "trust_tier": "direct",
        "title": "Persisted expert corpus marker",
        "abstract_or_summary": "Persisted corpus should override seed-only grounding.",
        "text": "persisted expert corpus marker: build the loop, expose traces, compare evidence-grounded worker outputs.",
        "citation_metadata": {"fixture": True},
    }
    persisted_signature = {
        "id": "expert_sig_persisted_marker",
        "signature_id": "expert_sig_persisted_marker",
        "lens_id": "minimal_builder_systems_lens",
        "source_person_id": "person_andrej_karpathy",
        "evidence_ids": ["src_persisted_expert_blog"],
        "long_term_problem": "How should agent systems preserve context across iterative research?",
        "method_pattern": "persisted_corpus_method_pattern",
        "evaluation_preference": "visible traces and small reproducible loops",
        "favored_failure_mode": "generic persona text without source-grounded tasks",
        "anti_pattern": "Do not rely only on static lens summaries.",
        "transfer_pattern": "corpus_to_research_task",
        "signature_json": {"fixture": True},
    }

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="persisted_corpus_depth_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="persisted_corpus_depth_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="persisted_corpus_depth_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="persisted_corpus_depth_test", artifact_dir=tmp_path, top_clusters=3)
        now = utc_now()
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type, trust_tier,
               title, abstract_or_summary, text_chunk_ref, citation_metadata_json, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                persisted_doc["id"],
                persisted_doc["lens_id"],
                persisted_doc["source_person_id"],
                persisted_doc["source_id"],
                persisted_doc["source_url"],
                persisted_doc["document_type"],
                persisted_doc["trust_tier"],
                persisted_doc["title"],
                persisted_doc["abstract_or_summary"],
                None,
                json.dumps(persisted_doc["citation_metadata"], ensure_ascii=False, sort_keys=True),
                json.dumps(persisted_doc, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO expert_idea_signatures
              (id, lens_id, source_person_id, evidence_ids_json, long_term_problem, method_pattern,
               evaluation_preference, favored_failure_mode, anti_pattern, transfer_pattern,
               signature_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                persisted_signature["id"],
                persisted_signature["lens_id"],
                persisted_signature["source_person_id"],
                json.dumps(persisted_signature["evidence_ids"], ensure_ascii=False, sort_keys=True),
                persisted_signature["long_term_problem"],
                persisted_signature["method_pattern"],
                persisted_signature["evaluation_preference"],
                persisted_signature["favored_failure_mode"],
                persisted_signature["anti_pattern"],
                persisted_signature["transfer_pattern"],
                json.dumps(persisted_signature["signature_json"], ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.commit()

        result = run_daily_heavy_analysis(
            conn,
            run_id="persisted_corpus_depth_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )

    assert result["expert_lens_depth_pass_count"] >= 1
    assert any("persisted expert corpus marker" in str(doc.get("text") or "") for doc in captured["expert_corpus_documents"])
    assert any(sig.get("method_pattern") == "persisted_corpus_method_pattern" for sig in captured["idea_signatures"])


def test_daily_heavy_promotes_expert_lens_debate_into_analysis_artifact(tmp_path: Path, monkeypatch) -> None:
    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        payload = dict(kwargs.get("fallback") or {})
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        state_path = tmp_path / "expert-depth-state-with-debate.json"
        state_path.write_text(
            json.dumps(
                {
                    "debate_output": {
                        "consensus": [{"point": "Use expert lenses to create executable research objects."}],
                        "disagreement": [{"axis": "minimal build loop versus benchmark-first rigor"}],
                        "blind_spots": [{"risk": "lens output may still be style transfer without corpus evidence"}],
                        "combined_experiments": [
                            {
                                "title": "Lens Debate Ablation",
                                "dataset": "curated signal benchmark",
                                "baseline": "neutral baseline only",
                                "metric": "specific experiment yield",
                                "code_plan": "toggle debate on/off and record traces",
                                "model_or_system": "Expert Lens RAG + Debate",
                                "compute_estimate": "small VPS run",
                                "minimal_experiment": "run 10 signals through both modes",
                                "expected_result": "debate creates more falsifiable experiments",
                                "falsification": "no improvement over neutral baseline",
                            }
                        ],
                        "winning_lens_contributions": [{"lens": "minimal_builder_systems_lens", "contribution": "minimal runnable loop"}],
                        "rejected_lens_claims": [{"claim": "persona alone improves depth", "reason": "unsupported"}],
                        "next_exploration_tasks": [{"task": "collect more expert corpus chunks"}],
                    },
                    "analysis_artifact": {
                        "research_problem_reframe": {"research_question": "How should expert lenses become research operators?"},
                        "novelty_gap_map": {"gaps": ["Need debate-visible experiments."]},
                        "invention_hypotheses": [{"hypothesis": "Debate improves experiment specificity."}],
                        "experiment_blueprints": [{"title": "Existing artifact experiment"}],
                        "method_transfer_candidates": [{"pattern": "lens_to_experiment"}],
                        "next_exploration_tasks": [{"task": "inspect rejected claims"}],
                    },
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return {
            "status": "pass",
            "iteration_id": "daily_expert_lens_debate_best",
            "overall_score": 9.7,
            "average_score": 9.8,
            "state_path": str(state_path),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="debate_promotion_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="debate_promotion_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="debate_promotion_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="debate_promotion_test", artifact_dir=tmp_path, top_clusters=3)

        run_daily_heavy_analysis(
            conn,
            run_id="debate_promotion_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        row = conn.execute("SELECT artifact_json FROM analysis_artifacts LIMIT 1").fetchone()

    artifact = json.loads(row["artifact_json"])
    debate = artifact["expert_lens_debate"]
    assert debate["consensus"]
    assert debate["disagreement"]
    assert debate["combined_experiments"]
    assert debate["winning_lens_contributions"]
    assert debate["rejected_lens_claims"]
    assert artifact["expert_lens_depth"]["cross_lens_debate"]["consensus"]


def test_daily_heavy_persists_expert_lens_followups_into_exploration_backlog(tmp_path: Path, monkeypatch) -> None:
    def fake_quality_checked_ai_agent(**kwargs: Any) -> dict[str, Any]:
        payload = dict(kwargs.get("fallback") or {})
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
        return payload

    def fake_expert_depth_loop(**kwargs: Any) -> dict[str, Any]:
        state_path = tmp_path / "expert-depth-state-with-followups.json"
        state_path.write_text(
            json.dumps(
                {
                    "debate_output": {
                        "consensus": [{"point": "Corpus-grounded lenses need another evidence pass."}],
                        "combined_experiments": [{"title": "Follow-up evidence ablation"}],
                        "next_exploration_tasks": [
                            {
                                "task_type": "expert_corpus_backfill",
                                "query": "collect expert corpus for artifact recovery benchmark",
                                "rationale": "The debate found corpus grounding as the missing evidence.",
                                "privacy_scope": "public",
                                "priority": "p0",
                            },
                            {
                                "task_type": "private_browser_followup",
                                "query": "check saved private notes about artifact workflow",
                                "rationale": "Use private notes only as a local interest prior.",
                                "privacy_scope": "private_personalized",
                                "priority": "p2",
                            },
                        ],
                    },
                    "analysis_artifact": {
                        "research_problem_reframe": {"research_question": "How should expert lenses feed exploration loops?"},
                        "novelty_gap_map": {"gaps": ["Need persistent follow-up tasks."]},
                        "invention_hypotheses": [{"hypothesis": "Backlog persistence improves loop continuity."}],
                        "experiment_blueprints": [{"title": "Backlog loop smoke test"}],
                        "method_transfer_candidates": [{"pattern": "debate_to_backlog"}],
                        "next_exploration_tasks": [
                            {
                                "task_type": "paper_lineage_search",
                                "query": "trace paper lineage for artifact-grounded research agents",
                                "rationale": "The artifact excerpt found paper-lineage evidence gaps.",
                                "privacy_scope": "public",
                            }
                        ],
                    },
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return {
            "status": "pass",
            "iteration_id": "daily_expert_lens_followup_best",
            "overall_score": 9.7,
            "average_score": 9.8,
            "state_path": str(state_path),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "loop_history": [{"iteration_id": "iter_1", "status": "completed"}],
        }

    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_ai_agent)
    monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_expert_lens_depth_loop", fake_expert_depth_loop)

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="debate_followup_test", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="debate_followup_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="debate_followup_test", artifact_dir=tmp_path, top_clusters=3)
        run_research_invention(conn, run_id="debate_followup_test", artifact_dir=tmp_path, top_clusters=3)

        result = run_daily_heavy_analysis(
            conn,
            run_id="debate_followup_test",
            artifact_dir=tmp_path,
            top_clusters=3,
            ai_mode="dynamic",
        )
        rows = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, query, rationale, task_json
            FROM exploration_tasks
            WHERE task_type IN ('expert_corpus_backfill', 'private_browser_followup', 'paper_lineage_search')
            ORDER BY task_type
            """
        ).fetchall()

    assert result["generated_exploration_task_count"] >= 3
    assert {row["task_type"] for row in rows} == {
        "expert_corpus_backfill",
        "paper_lineage_search",
        "private_browser_followup",
    }
    by_type = {row["task_type"]: row for row in rows}
    assert by_type["expert_corpus_backfill"]["status"] == "candidate"
    assert by_type["private_browser_followup"]["privacy_scope"] == "private_personalized"
    payload = json.loads(by_type["expert_corpus_backfill"]["task_json"])
    assert payload["generated_by"] == "daily_heavy_analysis_artifact"
    assert payload["source"] == "expert_lens_debate"
    assert payload["source_analysis_artifact_id"]


def test_daily_heavy_blocks_pass_artifact_without_source_document_chunks(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn)
        assign_topics_and_backfill(conn, run_id="missing_docs_test", artifact_dir=tmp_path)

        analysis_result = run_daily_heavy_analysis(
            conn,
            run_id="missing_docs_test",
            artifact_dir=tmp_path,
            top_clusters=3,
        )

        rows = conn.execute("SELECT status, artifact_json, quality_json FROM analysis_artifacts").fetchall()
        round_count = conn.execute("SELECT COUNT(*) FROM analysis_rounds").fetchone()[0]

    assert analysis_result["analysis_artifact_count"] == 0
    assert analysis_result["diagnostic_artifact_count"] == 1
    assert analysis_result["topic_artifact_count"] == 1
    assert analysis_result["blocked_topic_count"] >= 1
    assert analysis_result["round_count"] == 0
    assert round_count == 0
    assert rows
    statuses = {row["status"] for row in rows}
    assert statuses == {"blocked_missing_documents"}
    artifact = json.loads(rows[0]["artifact_json"])
    quality = json.loads(rows[0]["quality_json"])
    assert artifact["artifact_type"] == "analysis_gate_blocker"
    assert artifact["blocker"] == "missing_source_document_chunks"
    assert quality["status"] == "blocked_missing_documents"
    assert "missing_source_document_chunks" in quality["blockers"]


def test_dynamic_research_expansion_keeps_fallback_lanes_out_of_formal_state(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fallback_quality_lane(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "fallback", "provider": "cpa_chatgpt"},
            "_quality": {
                "status": "fail",
                "score": 0.49,
                "blockers": ["ai_execution_not_completed:fallback"],
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        fallback_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="fallback_expansion", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="fallback_expansion", artifact_dir=tmp_path)
        before_tasks = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0]

        result = run_research_expansion(
            conn,
            run_id="fallback_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="dynamic",
        )

        round_statuses = {
            row[0]
            for row in conn.execute(
                "SELECT status FROM analysis_rounds WHERE analysis_run_id = ?",
                (result["analysis_run_id"],),
            ).fetchall()
        }
        after_tasks = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0]
        hypothesis_count = conn.execute("SELECT COUNT(*) FROM research_hypotheses").fetchone()[0]

    assert result["status"] == "blocked_model_unavailable"
    assert result["accepted_round_count"] == 0
    assert result["blocked_round_count"] == result["round_count"]
    assert round_statuses == {"blocked_model_unavailable"}
    assert hypothesis_count == 0
    assert after_tasks == before_tasks


def test_research_expansion_synthesis_receives_accepted_prior_lane_outputs(
    tmp_path: Path,
    monkeypatch,
) -> None:
    synthesis_call: dict[str, Any] = {}

    def cumulative_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        if lane_id == "deep_loop_synthesis_agent":
            synthesis_call.update(kwargs)
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        cumulative_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="cumulative_expansion", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="cumulative_expansion", artifact_dir=tmp_path)
        result = run_research_expansion(
            conn,
            run_id="cumulative_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent", "paper_lineage_agent", "deep_loop_synthesis_agent"),
            ai_mode="dynamic",
        )

    assert result["status"] == "pass"
    prior_outputs = synthesis_call["evidence_pack"]["specialist_lane_outputs"]
    assert set(prior_outputs) == {"lab_strategy_agent", "paper_lineage_agent"}
    assert "labs" in prior_outputs["lab_strategy_agent"]
    assert "lineage_summary" in prior_outputs["paper_lineage_agent"]
    assert "_ai" not in prior_outputs["lab_strategy_agent"]
    assert "_quality" not in prior_outputs["paper_lineage_agent"]


def test_synthesis_grounding_validator_rejects_fabricated_or_malformed_citations() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ]
    }
    malformed = {
        "cross_lane_synthesis": "not-an-object",
        "integrated_findings": [
            {
                "claim": "A fabricated claim.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_fabricated"],
                "source_urls": ["https://example.com/fabricated"],
                "mechanism": "Unsupported.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [],
        "method_transfer": [],
        "experiment_protocol": "not-an-object",
        "personal_research_paths": [],
        "next_moves": [],
    }

    blockers = _synthesis_grounding_blockers(malformed, context=context)

    assert "invalid_synthesis_field_type:cross_lane_synthesis" in blockers
    assert "invalid_synthesis_field_type:experiment_protocol" in blockers
    assert "unknown_synthesis_evidence_id:chunk_fabricated" in blockers
    assert "unknown_synthesis_source_url:https://example.com/fabricated" in blockers
    assert "empty_synthesis_field:research_hypotheses" in blockers


def test_synthesis_grounding_validator_enforces_nested_types_and_record_binding() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_a",
                "normalized_event_id": "norm_a",
                "chunk_id": "chunk_a",
                "source_url": "https://example.com/a",
            },
            {
                "document_id": "doc_b",
                "normalized_event_id": "norm_b",
                "chunk_id": "chunk_b",
                "source_url": "https://example.com/b",
            },
        ]
    }
    malformed = {
        "loop_state": {
            "source_document_chunks": "two",
            "signals": 1,
            "publications": 0,
            "edges": 0,
        },
        "cross_lane_synthesis": {
            "accepted_lanes": True,
            "consensus": ["One bounded claim."],
            "disagreements": [],
            "missing_evidence": [],
            "accepted_contributions": [],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "A mismatched citation.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_a"],
                "source_urls": ["https://example.com/b"],
                "mechanism": "The ID and URL belong to different records.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A bounded hypothesis.",
                "evidence_ids": ["norm_a"],
                "falsification": "A contrary result.",
                "experiment": "Run a bounded test.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "method",
                "target_domain": "target",
                "transfers_unchanged": "not-a-list",
                "adaptations_required": ["adaptation"],
                "validation": "validate",
            }
        ],
        "experiment_protocol": {
            "objective": "objective",
            "baseline": "baseline",
            "variables": "not-a-list",
            "controls": ["control"],
            "metrics": ["metric"],
            "repetitions": "three",
            "compute": "CPU",
            "success_criteria": ["success"],
            "failure_criteria": ["failure"],
        },
        "personal_research_paths": ["not-an-object"],
        "next_moves": [
            {
                "action": 7,
                "rationale": "reason",
                "evidence_needed": ["chunk_a"],
                "completion_criterion": "done",
            }
        ],
        "judgment": "judgment",
        "uncertainty": "medium",
        "_ai": {"status": "completed", "provider": "cpa_chatgpt"},
        "_quality": {"status": "pass", "semantic_status": "pass"},
    }

    acceptance = _classify_expansion_lane_payload(
        malformed,
        lane_id="deep_loop_synthesis_agent",
        ai_mode="dynamic",
        context=context,
    )

    assert acceptance["accepted"] is False
    blockers = set(acceptance["blockers"])
    assert "invalid_synthesis_item_field_type:loop_state.source_document_chunks" in blockers
    assert "invalid_synthesis_item_field_type:cross_lane_synthesis.accepted_lanes" in blockers
    assert "invalid_synthesis_item_field_type:method_transfer[0].transfers_unchanged" in blockers
    assert "invalid_synthesis_item_field_type:experiment_protocol.variables" in blockers
    assert "invalid_synthesis_item_type:personal_research_paths[0]" in blockers
    assert "invalid_synthesis_item_field_type:next_moves[0].action" in blockers
    assert "unbound_synthesis_evidence_id:chunk_a" in blockers
    assert "unbound_synthesis_source_url:https://example.com/b" in blockers


def test_synthesis_grounding_validator_accepts_rich_live_loop_state_shape() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ]
    }
    payload = {
        "loop_state": {
            "accepted_specialist_lanes": ["paper_lineage_agent"],
            "counts": {"source_document_chunks": 1, "publication_records": 0},
            "current_phase": "reproduction",
            "deduplication_key": "norm_real",
            "empirical_status": "blocked",
            "open_gates": ["Recover the official benchmark."],
            "resolved": ["The document is readable."],
            "synthesis_status": "complete",
        },
        "cross_lane_synthesis": {
            "accepted_lanes": ["paper_lineage_agent"],
            "consensus": ["The source supports one bounded claim."],
            "disagreements": [],
            "missing_evidence": ["Official benchmark"],
            "accepted_contributions": ["A bounded lineage contribution."],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "One bounded fact.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_real"],
                "source_urls": ["https://example.com/real"],
                "mechanism": "The claim appears in the captured chunk.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A testable hypothesis.",
                "evidence_ids": ["norm_real"],
                "falsification": "The controlled result is absent.",
                "experiment": "Run the controlled comparison.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "controlled comparison",
                "target_domain": "another benchmark",
                "transfers_unchanged": ["fixed baseline"],
                "adaptations_required": ["domain-specific metric"],
                "validation": "Pre-register and compare.",
            }
        ],
        "experiment_protocol": {
            "objective": "Test the hypothesis.",
            "baseline": "Pinned baseline.",
            "variables": ["intervention"],
            "controls": ["fixed input"],
            "metrics": ["correctness"],
            "repetitions": "Three runs.",
            "compute": "One CPU hour.",
            "success_criteria": ["Metric improves."],
            "failure_criteria": ["Metric does not improve."],
        },
        "personal_research_paths": [
            {
                "path": "reproduce",
                "prerequisites": ["Read the source."],
                "steps": ["Run the experiment."],
                "deliverable": "A result bundle.",
            }
        ],
        "next_moves": [
            {
                "action": "recover_benchmark",
                "rationale": "The benchmark is missing.",
                "evidence_needed": ["Official benchmark"],
                "completion_criterion": "The benchmark is checksummed.",
            }
        ],
        "judgment": "Proceed only after benchmark recovery.",
        "uncertainty": "medium",
    }

    assert _synthesis_grounding_blockers(payload, context=context) == []


def test_synthesis_classifier_compiles_rich_research_state_into_runtime_inventory() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ],
        "signals": [{"normalized_event_id": "norm_real", "url": "https://example.com/real"}],
        "publications": [],
        "edges": [],
        "specialist_lane_outputs": {
            "paper_lineage_agent": {"summary": "Bounded lineage."},
            "reproduction_planner_agent": {"summary": "Blocked reproduction."},
        },
    }
    rich_loop_state = {
        "phase": "revised_deep_loop_synthesis",
        "status": "formal scope validation complete; empirical execution blocked",
        "topic_boundary": "The admitted source family only.",
        "causal_status": {
            "established_effects": 0,
            "production_transfer_status": "unvalidated",
        },
        "evidence_scope_ledger": {
            "scope_rule": "Only admitted evidence may support formal claims."
        },
        "remaining_blockers": ["No admitted runnable artifact."],
    }
    payload = {
        "topic_id": "topic_real",
        "lane_id": "deep_loop_synthesis_agent",
        "summary": "An evidence-bounded synthesis.",
        "loop_state": rich_loop_state,
        "cross_lane_synthesis": {
            "accepted_lanes": ["paper_lineage_agent", "reproduction_planner_agent"],
            "consensus": ["The source supports one bounded claim."],
            "disagreements": [],
            "missing_evidence": ["Runnable artifact"],
            "accepted_contributions": ["Bounded lineage and reproduction gap."],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "One bounded fact.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_real"],
                "source_urls": ["https://example.com/real"],
                "mechanism": "The captured chunk states the claim.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A controlled intervention may change the outcome.",
                "evidence_ids": ["norm_real"],
                "falsification": "The preregistered effect is absent.",
                "experiment": "Run a controlled comparison.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "controlled comparison",
                "target_domain": "a related benchmark",
                "transfers_unchanged": ["fixed baseline"],
                "adaptations_required": ["domain metric"],
                "validation": "Preregister and compare.",
            }
        ],
        "experiment_protocol": {
            "objective": "Test the bounded hypothesis.",
            "baseline": "Pinned baseline.",
            "variables": ["intervention"],
            "controls": ["fixed input"],
            "metrics": ["correctness"],
            "repetitions": "Three seeded runs.",
            "compute": "One CPU hour.",
            "success_criteria": ["Metric improves."],
            "failure_criteria": ["Metric does not improve."],
        },
        "personal_research_paths": [
            {
                "path": "reproduce",
                "prerequisites": ["Read the admitted source."],
                "steps": ["Run the controlled experiment."],
                "deliverable": "A result bundle.",
            }
        ],
        "next_moves": [
            {
                "action": "recover_artifact",
                "rationale": "Execution is currently blocked.",
                "evidence_needed": ["Runnable artifact"],
                "completion_criterion": "The artifact is checksummed.",
            }
        ],
        "judgment": "Proceed only after artifact recovery.",
        "uncertainty": "medium",
        "_ai": {"status": "completed", "provider": "cpa_chatgpt"},
        "_quality": {
            "status": "pass",
            "semantic_status": "pass",
            "semantic_score": 0.96,
        },
    }

    acceptance = _classify_expansion_lane_payload(
        payload,
        lane_id="deep_loop_synthesis_agent",
        ai_mode="dynamic",
        context=context,
    )

    assert acceptance["accepted"] is True
    assert payload["loop_state"]["causal_status"] == rich_loop_state["causal_status"]
    assert payload["loop_state"]["pack_reported_counts"] == {
        "accepted_specialist_lanes": 2,
        "edges": 0,
        "publications": 0,
        "signals": 1,
        "source_document_chunks": 1,
    }
    assert payload["loop_state"]["accepted_specialist_lanes"] == [
        "paper_lineage_agent",
        "reproduction_planner_agent",
    ]


def test_synthesis_grounding_validator_accepts_nested_live_inventory_loop_state() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ]
    }
    payload = {
        "loop_state": {
            "accepted_lane_count": 2,
            "accepted_lanes": ["paper_lineage_agent", "reproduction_planner_agent"],
            "inventory_state": {
                "displayed_arrays": {
                    "source_document_chunks": 1,
                    "publications": 0,
                    "signal_records": 1,
                },
                "fallback_reported_counts": {
                    "source_document_chunks": 1,
                    "publications": 0,
                },
            },
            "stage": "Integrated synthesis complete; empirical validation pending.",
            "promotion_gate": "Recover the official benchmark before promotion.",
            "reproduction_state": {
                "current_status": "Faithful reproduction is blocked pending artifacts."
            },
        },
        "cross_lane_synthesis": {
            "accepted_lanes": ["paper_lineage_agent", "reproduction_planner_agent"],
            "consensus": ["The source supports one bounded claim."],
            "disagreements": [],
            "missing_evidence": ["Official benchmark"],
            "accepted_contributions": ["A bounded lineage contribution."],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "One bounded fact.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_real"],
                "source_urls": ["https://example.com/real"],
                "mechanism": "The claim appears in the captured chunk.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A testable hypothesis.",
                "evidence_ids": ["norm_real"],
                "falsification": "The controlled result is absent.",
                "experiment": "Run the controlled comparison.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "controlled comparison",
                "target_domain": "another benchmark",
                "transfers_unchanged": ["fixed baseline"],
                "adaptations_required": ["domain-specific metric"],
                "validation": "Pre-register and compare.",
            }
        ],
        "experiment_protocol": {
            "objective": "Test the hypothesis.",
            "baseline": "Pinned baseline.",
            "variables": ["intervention"],
            "controls": ["fixed input"],
            "metrics": ["correctness"],
            "repetitions": "Three runs.",
            "compute": "One CPU hour.",
            "success_criteria": ["Metric improves."],
            "failure_criteria": ["Metric does not improve."],
        },
        "personal_research_paths": [
            {
                "path": "reproduce",
                "prerequisites": ["Read the source."],
                "steps": ["Run the experiment."],
                "deliverable": "A result bundle.",
            }
        ],
        "next_moves": [
            {
                "action": "recover_benchmark",
                "rationale": "The benchmark is missing.",
                "evidence_needed": ["Official benchmark"],
                "completion_criterion": "The benchmark is checksummed.",
            }
        ],
        "judgment": "Proceed only after benchmark recovery.",
        "uncertainty": "medium",
    }

    assert _synthesis_grounding_blockers(payload, context=context) == []


def test_synthesis_grounding_validator_accepts_reconciled_empirical_loop_state() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ]
    }
    payload = {
        "loop_state": {
            "accepted_specialist_lanes": 4,
            "count_reconciliation": {
                "visible_arrays": {
                    "source_document_chunks": 1,
                    "publications": 0,
                    "signals": 1,
                    "edges": 0,
                },
                "fallback_reported": {
                    "source_document_chunks": 1,
                    "publications": 0,
                    "signals": 2,
                    "edges": 0,
                },
                "status": "The visible signal array does not reconcile with fallback counts.",
            },
            "current_stage": "Integrated synthesis complete; empirical validation pending.",
            "deduplication_rule": "Repeated representations count as one source family.",
            "empirical_status": {
                "reported_architecture": "supported as source-reported design",
                "faithful_reproduction": "blocked pending artifacts",
            },
            "primary_blockers": ["Pinned artifacts", "Execution evidence"],
            "topic_reported_evidence_count": 1,
        },
        "cross_lane_synthesis": {
            "accepted_lanes": ["paper_lineage_agent", "reproduction_planner_agent"],
            "consensus": ["The source supports one bounded claim."],
            "disagreements": [],
            "missing_evidence": ["Official benchmark"],
            "accepted_contributions": ["A bounded lineage contribution."],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "One bounded fact.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_real"],
                "source_urls": ["https://example.com/real"],
                "mechanism": "The claim appears in the captured chunk.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A testable hypothesis.",
                "evidence_ids": ["norm_real"],
                "falsification": "The controlled result is absent.",
                "experiment": "Run the controlled comparison.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "controlled comparison",
                "target_domain": "another benchmark",
                "transfers_unchanged": ["fixed baseline"],
                "adaptations_required": ["domain-specific metric"],
                "validation": "Pre-register and compare.",
            }
        ],
        "experiment_protocol": {
            "objective": "Test the hypothesis.",
            "baseline": "Pinned baseline.",
            "variables": ["intervention"],
            "controls": ["fixed input"],
            "metrics": ["correctness"],
            "repetitions": "Three runs.",
            "compute": "One CPU hour.",
            "success_criteria": ["Metric improves."],
            "failure_criteria": ["Metric does not improve."],
        },
        "personal_research_paths": [
            {
                "path": "reproduce",
                "prerequisites": ["Read the source."],
                "steps": ["Run the experiment."],
                "deliverable": "A result bundle.",
            }
        ],
        "next_moves": [
            {
                "action": "recover_benchmark",
                "rationale": "The benchmark is missing.",
                "evidence_needed": ["Official benchmark"],
                "completion_criterion": "The benchmark is checksummed.",
            }
        ],
        "judgment": "Proceed only after benchmark recovery.",
        "uncertainty": "medium",
    }

    assert _synthesis_grounding_blockers(payload, context=context) == []


def test_synthesis_grounding_validator_accepts_textual_count_reconciliation() -> None:
    context = {
        "source_documents": [
            {
                "document_id": "doc_real",
                "normalized_event_id": "norm_real",
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/real",
            }
        ]
    }
    payload = {
        "loop_state": {
            "accepted_lane_count": 1,
            "accepted_lanes": ["paper_lineage_agent"],
            "count_reconciliation": (
                "Fallback counts exceed serialized arrays, so they are retained as a "
                "data-quality flag and not counted as corroboration."
            ),
            "serialized_section_counts": {"source_document_chunks": 1},
            "fallback_reported_counts": {"source_document_chunks": 2},
            "stage": "Integrated synthesis complete; empirical validation pending.",
        },
        "cross_lane_synthesis": {
            "accepted_lanes": ["paper_lineage_agent"],
            "consensus": ["The source supports one bounded claim."],
            "disagreements": [],
            "missing_evidence": ["Official benchmark"],
            "accepted_contributions": ["A bounded lineage contribution."],
            "rejected_contributions": [],
        },
        "integrated_findings": [
            {
                "claim": "One bounded fact.",
                "claim_type": "fact",
                "evidence_ids": ["chunk_real"],
                "source_urls": ["https://example.com/real"],
                "mechanism": "The claim appears in the captured chunk.",
                "uncertainty": "low",
            }
        ],
        "research_hypotheses": [
            {
                "hypothesis": "A testable hypothesis.",
                "evidence_ids": ["norm_real"],
                "falsification": "The controlled result is absent.",
                "experiment": "Run the controlled comparison.",
            }
        ],
        "method_transfer": [
            {
                "source_method": "controlled comparison",
                "target_domain": "another benchmark",
                "transfers_unchanged": ["fixed baseline"],
                "adaptations_required": ["domain-specific metric"],
                "validation": "Pre-register and compare.",
            }
        ],
        "experiment_protocol": {
            "objective": "Test the hypothesis.",
            "baseline": "Pinned baseline.",
            "variables": ["intervention"],
            "controls": ["fixed input"],
            "metrics": ["correctness"],
            "repetitions": "Three runs.",
            "compute": "One CPU hour.",
            "success_criteria": ["Metric improves."],
            "failure_criteria": ["Metric does not improve."],
        },
        "personal_research_paths": [
            {
                "path": "reproduce",
                "prerequisites": ["Read the source."],
                "steps": ["Run the experiment."],
                "deliverable": "A result bundle.",
            }
        ],
        "next_moves": [
            {
                "action": "recover_benchmark",
                "rationale": "The benchmark is missing.",
                "evidence_needed": ["Official benchmark"],
                "completion_criterion": "The benchmark is checksummed.",
            }
        ],
        "judgment": "Proceed only after benchmark recovery.",
        "uncertainty": "medium",
    }

    assert _synthesis_grounding_blockers(payload, context=context) == []


def test_synthesis_grounding_validator_accepts_fallback_inventory_count_map() -> None:
    blockers = _synthesis_grounding_blockers(
        {
            "loop_state": {
                "accepted_lane_count": 4,
                "accepted_lanes": [
                    "lab_strategy_agent",
                    "paper_lineage_agent",
                    "reproduction_planner_agent",
                    "insight_mining_agent",
                ],
                "reported_inventory_from_fallback": {
                    "source_document_chunks": 438,
                    "signals": 18,
                    "publications": 2,
                    "edges": 20,
                },
                "stage": "integrated_synthesis_complete",
            },
            "cross_lane_synthesis": {},
            "integrated_findings": [],
            "research_hypotheses": [],
            "method_transfer": [],
            "experiment_protocol": {},
            "personal_research_paths": [],
            "next_moves": [],
            "judgment": "Evidence-bound synthesis.",
            "uncertainty": "medium",
        },
        context={"source_documents": []},
    )

    assert "invalid_synthesis_loop_state_schema" not in blockers


def test_synthesis_grounding_validator_accepts_pack_reported_loop_state() -> None:
    blockers = _synthesis_grounding_blockers(
        {
            "loop_state": {
                "topic_id": "topic_kernel_design_autoresearch",
                "phase": "integrated_synthesis_complete",
                "evidence_boundary": "Only the supplied evidence pack was admitted.",
                "pack_reported_counts": {
                    "accepted_specialist_lanes": 4,
                    "signals": 20,
                    "source_document_chunks": 115,
                },
                "active_blockers": ["Official implementation artifact is missing."],
                "resolved_in_this_loop": ["Claims were separated by epistemic type."],
                "experiment_readiness": {
                    "schema_inspection": "runnable",
                    "faithful_reproduction": "blocked pending artifacts",
                },
                "deduplication_rule": "Duplicate URLs count as one source family.",
                "promotion_rule": "Do not promote unverified comparative claims.",
            },
            "cross_lane_synthesis": {},
            "integrated_findings": [],
            "research_hypotheses": [],
            "method_transfer": [],
            "experiment_protocol": {},
            "personal_research_paths": [],
            "next_moves": [],
            "judgment": "Evidence-bound synthesis.",
            "uncertainty": "medium",
        },
        context={"source_documents": []},
    )

    assert "invalid_synthesis_loop_state_schema" not in blockers
    assert not any(blocker.startswith("invalid_synthesis_item_field_type:loop_state") for blocker in blockers)


def test_synthesis_evidence_catalog_binds_graph_edges_to_their_source() -> None:
    catalog = _evidence_catalog(
        {
            "edges": [
                {
                    "id": "ent_edge_real",
                    "evidence_event_id": "norm_paper",
                    "source_url": "https://arxiv.org/abs/2501.01005v2",
                }
            ]
        }
    )

    assert catalog["ent_edge_real"] == {"https://arxiv.org/abs/2501.01005v2"}
    assert catalog["norm_paper"] == {"https://arxiv.org/abs/2501.01005v2"}


def test_synthesis_citation_repair_adds_only_verified_missing_record_urls() -> None:
    payload = {
        "integrated_findings": [
            {
                "claim": "A bounded paper finding.",
                "evidence_ids": ["chunk_real", "norm_related", "chunk_unknown"],
                "source_urls": ["https://example.com/related"],
            }
        ]
    }
    context = {
        "source_documents": [
            {
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/paper",
            }
        ],
        "signals": [
            {
                "normalized_event_id": "norm_related",
                "url": "https://example.com/related",
            }
        ],
    }

    repairs = _repair_synthesis_citation_bindings(payload, context=context)

    assert repairs == [
        {
            "evidence_id": "chunk_real",
            "finding_index": 0,
            "source_url": "https://example.com/paper",
        }
    ]
    assert payload["integrated_findings"][0]["source_urls"] == [
        "https://example.com/related",
        "https://example.com/paper",
    ]


def test_synthesis_citation_repair_removes_topic_identity_but_keeps_real_evidence() -> None:
    payload = {
        "topic_id": "topic_real",
        "integrated_findings": [
            {
                "claim": "A finding grounded by the captured source chunk.",
                "evidence_ids": ["topic_real", "chunk_real"],
                "source_urls": ["https://example.com/paper"],
            }
        ],
    }
    context = {
        "source_documents": [
            {
                "chunk_id": "chunk_real",
                "source_url": "https://example.com/paper",
            }
        ]
    }

    repairs = _repair_synthesis_citation_bindings(payload, context=context)

    assert payload["integrated_findings"][0]["evidence_ids"] == ["chunk_real"]
    assert repairs == [
        {
            "evidence_id": "topic_real",
            "finding_index": 0,
            "repair": "non_evidence_topic_id_removed",
        }
    ]
    assert not any(
        blocker.startswith("unknown_synthesis_evidence_id:")
        for blocker in _synthesis_grounding_blockers(payload, context=context)
    )


def test_synthesis_citation_repair_does_not_promote_topic_identity_without_evidence() -> None:
    payload = {
        "topic_id": "topic_real",
        "integrated_findings": [
            {
                "claim": "An unsupported finding.",
                "evidence_ids": ["topic_real"],
                "source_urls": [],
            }
        ],
    }

    repairs = _repair_synthesis_citation_bindings(payload, context={"source_documents": []})

    assert payload["integrated_findings"][0]["evidence_ids"] == []
    assert repairs == [
        {
            "evidence_id": "topic_real",
            "finding_index": 0,
            "repair": "non_evidence_topic_id_removed",
        }
    ]
    assert "missing_synthesis_evidence_ids:integrated_findings[0]" in (
        _synthesis_grounding_blockers(payload, context={"source_documents": []})
    )


def test_synthesis_context_hydrates_exact_chunks_referenced_by_accepted_lanes(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, source_url, title, extraction_method,
               privacy_scope, raw_json, created_at, updated_at)
            VALUES ('doc_lane', NULL, 'https://example.com/lane-paper', 'Lane paper',
                    'fixture', 'public', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_lane', 'doc_lane', 0, '[]', 'Exact paper evidence.', 21,
                    'chunk-hash-lane', '{}', ?)
            """,
            (utc_now(),),
        )
        conn.commit()
        context = {
            "source_documents": [
                {
                    "document_id": "doc_visible",
                    "chunk_id": "chunk_visible",
                    "source_url": "https://example.com/visible",
                    "text": "Visible evidence.",
                }
            ]
        }
        outputs = {
            "paper_lineage_agent": {
                "lineage": [
                    {
                        "claim": "The lane paper is prior work.",
                        "evidence_ids": ["chunk_lane"],
                    }
                ]
            }
        }

        hydrated = _context_with_referenced_source_documents(conn, context, outputs)

    assert hydrated["source_documents"][0]["chunk_id"] == "chunk_lane"
    assert hydrated["source_documents"][0]["source_url"] == "https://example.com/lane-paper"
    assert hydrated["source_documents"][1]["chunk_id"] == "chunk_visible"


def test_research_expansion_checkpoint_digest_changes_with_evidence_context() -> None:
    outputs = {"paper_lineage_agent": {"summary": "Stable derived analysis."}}
    first = _accepted_prior_output_digest(
        outputs,
        context={
            "source_documents": [
                {
                    "document_id": "doc_a",
                    "chunk_id": "chunk_a",
                    "source_url": "https://example.com/a",
                }
            ]
        },
    )
    second = _accepted_prior_output_digest(
        outputs,
        context={
            "source_documents": [
                {
                    "document_id": "doc_b",
                    "chunk_id": "chunk_b",
                    "source_url": "https://example.com/b",
                }
            ]
        },
    )

    assert first != second


def test_synthesis_grounding_validator_rejects_malformed_nested_inventory_counts() -> None:
    blockers = _synthesis_grounding_blockers(
        {
            "loop_state": {
                "accepted_lane_count": True,
                "accepted_lanes": ["paper_lineage_agent"],
                "accepted_specialist_lanes": True,
                "empirical_status": {"reproduction": 3},
                "count_reconciliation": {
                    "visible_arrays": {"signals": "many"}
                },
                "inventory_state": {
                    "displayed_arrays": {"source_document_chunks": "one"}
                },
            },
            "cross_lane_synthesis": {},
            "integrated_findings": [],
            "research_hypotheses": [],
            "method_transfer": [],
            "experiment_protocol": {},
            "personal_research_paths": [],
            "next_moves": [],
            "judgment": "Blocked.",
            "uncertainty": "high",
        },
        context={"source_documents": []},
    )

    assert "invalid_synthesis_item_field_type:loop_state.accepted_lane_count" in blockers
    assert "invalid_synthesis_item_field_type:loop_state.accepted_specialist_lanes" in blockers
    assert "invalid_synthesis_item_field_type:loop_state.empirical_status.reproduction" in blockers
    assert (
        "invalid_synthesis_item_field_type:loop_state.count_reconciliation.visible_arrays.signals"
        in blockers
    )
    assert (
        "invalid_synthesis_item_field_type:loop_state.inventory_state.displayed_arrays.source_document_chunks"
        in blockers
    )


def test_research_expansion_invalidates_synthesis_when_upstream_acceptance_changes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    lab_should_fail = {"value": True}
    calls: list[str] = []

    def changing_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        calls.append(lane_id)
        payload = dict(kwargs.get("fallback") or {})
        quality = {
            "status": "pass",
            "semantic_status": "pass",
            "semantic_score": 0.91,
        }
        if lane_id == "lab_strategy_agent" and lab_should_fail["value"]:
            quality = {"status": "fail", "blockers": ["fixture_upstream_failure"]}
        return {
            **payload,
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": quality,
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        changing_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="dependency_resume", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="dependency_resume", artifact_dir=tmp_path)
        first = run_research_expansion(
            conn,
            run_id="dependency_resume",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent", "deep_loop_synthesis_agent"),
            ai_mode="dynamic",
        )

    assert first["status"] == "partial_quality_failure"
    assert calls.count("deep_loop_synthesis_agent") == 1

    calls.clear()
    lab_should_fail["value"] = False
    with _conn(tmp_path) as conn:
        second = run_research_expansion(
            conn,
            run_id="dependency_resume",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent", "deep_loop_synthesis_agent"),
            ai_mode="dynamic",
        )
        synthesis = conn.execute(
            "SELECT raw_json FROM analysis_rounds WHERE analysis_run_id=? AND lane_id='deep_loop_synthesis_agent'",
            (second["analysis_run_id"],),
        ).fetchone()

    assert second["status"] == "pass"
    assert calls == ["lab_strategy_agent", "deep_loop_synthesis_agent"]
    assert synthesis is not None
    assert json.loads(synthesis["raw_json"])["cross_lane_synthesis"]["accepted_lanes"] == [
        "lab_strategy_agent"
    ]


def test_research_expansion_never_promotes_diagnostic_synthesis_fallback(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def skipped_synthesis(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "skipped", "provider": "deterministic"},
            "_quality": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        skipped_synthesis,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="diagnostic_synthesis", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="diagnostic_synthesis", artifact_dir=tmp_path)
        result = run_research_expansion(
            conn,
            run_id="diagnostic_synthesis",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("deep_loop_synthesis_agent",),
            ai_mode=None,
        )
        status = conn.execute(
            "SELECT status FROM analysis_rounds WHERE analysis_run_id=? AND lane_id='deep_loop_synthesis_agent'",
            (result["analysis_run_id"],),
        ).fetchone()["status"]

    assert result["status"] == "partial_quality_failure"
    assert result["accepted_round_count"] == 0
    assert status == "diagnostic_only"


def test_research_expansion_rejects_completed_deterministic_synthesis_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def dishonest_deterministic_receipt(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "deterministic"},
            "_quality": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        dishonest_deterministic_receipt,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="dishonest_receipt", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="dishonest_receipt", artifact_dir=tmp_path)
        result = run_research_expansion(
            conn,
            run_id="dishonest_receipt",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("deep_loop_synthesis_agent",),
            ai_mode=None,
        )
        status = conn.execute(
            "SELECT status FROM analysis_rounds WHERE analysis_run_id=?",
            (result["analysis_run_id"],),
        ).fetchone()["status"]

    assert result["status"] == "partial_quality_failure"
    assert result["accepted_round_count"] == 0
    assert status == "diagnostic_only"


def test_research_expansion_checkpoints_and_resumes_completed_lanes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []
    fail_second_lane = {"enabled": True}

    def checkpointing_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        calls.append(lane_id)
        if lane_id == "paper_lineage_agent" and fail_second_lane["enabled"]:
            raise RuntimeError("simulated_worker_termination")
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        checkpointing_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="checkpoint_expansion", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="checkpoint_expansion", artifact_dir=tmp_path)

    with pytest.raises(RuntimeError, match="simulated_worker_termination"):
        with _conn(tmp_path) as conn:
            run_research_expansion(
                conn,
                run_id="checkpoint_expansion",
                artifact_dir=tmp_path,
                top_clusters=1,
                lanes=("lab_strategy_agent", "paper_lineage_agent"),
                ai_mode="dynamic",
            )

    with _conn(tmp_path) as conn:
        persisted = conn.execute(
            "SELECT lane_id, status FROM analysis_rounds ORDER BY lane_id"
        ).fetchall()
    assert [(row["lane_id"], row["status"]) for row in persisted] == [
        ("lab_strategy_agent", "completed")
    ]

    calls.clear()
    fail_second_lane["enabled"] = False
    with _conn(tmp_path) as conn:
        result = run_research_expansion(
            conn,
            run_id="checkpoint_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent", "paper_lineage_agent"),
            ai_mode="dynamic",
        )

    assert result["status"] == "pass"
    assert result["resumed_round_count"] == 1
    assert calls == ["paper_lineage_agent"]


def test_research_expansion_reclassifies_persisted_lane_before_rerunning_model(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []

    def accepted_quality_lane(**kwargs: Any) -> dict[str, Any]:
        calls.append(str(kwargs["agent_id"]))
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        accepted_quality_lane,
    )
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="reclassify_expansion", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="reclassify_expansion", artifact_dir=tmp_path)
        first = run_research_expansion(
            conn,
            run_id="reclassify_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )
        conn.execute(
            "UPDATE analysis_rounds SET status='failed_quality_gate' WHERE analysis_run_id=?",
            (first["analysis_run_id"],),
        )
        conn.commit()

    calls.clear()
    with _conn(tmp_path) as conn:
        second = run_research_expansion(
            conn,
            run_id="reclassify_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )

    assert second["status"] == "pass"
    assert second["resumed_round_count"] == 1
    assert calls == []


def test_research_expansion_recovers_accepted_immutable_primary_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def accepted_quality_lane(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.93,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        accepted_quality_lane,
    )
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="receipt_recovery", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="receipt_recovery", artifact_dir=tmp_path)
        first = run_research_expansion(
            conn,
            run_id="receipt_recovery",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT ar.raw_json, ar.topic_id, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='lab_strategy_agent'
            """,
            (first["analysis_run_id"],),
        ).fetchone()
        assert row is not None
        accepted_output = json.loads(row["raw_json"])
        topic_id = str(row["topic_id"])

        context_id = "ctx_receipt_recovery"
        execution_signature = {"fixture": "research-expansion-recovery-v1"}

        def receipt_digest(value: Any) -> str:
            encoded = json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()

        shared_context = {
            "context_id": context_id,
            "agent_id": "lab_strategy_agent",
            "run_id": "receipt_recovery",
            "topic": {"id": topic_id},
            "privacy_scope": "public",
            "execution_signature": execution_signature,
        }
        context_path = tmp_path / "agent-shared-context" / f"{context_id}.json"
        context_path.parent.mkdir(parents=True, exist_ok=True)
        context_path.write_text(
            json.dumps(shared_context, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        receipt_path = tmp_path / "agent-primary-results" / context_id / "attempt-1.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "context_id": context_id,
                    "attempt": 1,
                    "input_sha256": "fixture-input",
                    "output_sha256": receipt_digest(accepted_output),
                    "execution_signature_sha256": receipt_digest(execution_signature),
                    "quality_disposition": "accepted",
                    "privacy_scope": "public",
                    "export_policy": "non_exportable",
                    "completed_at": utc_now(),
                    "output": accepted_output,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        failed_payload = {
            "topic_id": topic_id,
            "lane_id": "lab_strategy_agent",
            "summary": "provider fallback",
            "_upstream_lane_digest": "invalid",
            "_ai": {"status": "fallback", "provider": "dynamic", "fallback_used": True},
            "_quality": {"status": "fail", "blockers": ["provider_unavailable"]},
        }
        conn.execute(
            """
            UPDATE analysis_rounds
            SET status='blocked_model_unavailable', raw_json=?
            WHERE analysis_run_id=? AND lane_id='lab_strategy_agent'
            """,
            (json.dumps(failed_payload, sort_keys=True), first["analysis_run_id"]),
        )
        Path(row["uri"]).write_text(
            json.dumps(failed_payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        conn.commit()

    def must_not_call_provider(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("accepted immutable receipt should be recovered before provider call")

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        must_not_call_provider,
    )
    with _conn(tmp_path) as conn:
        second = run_research_expansion(
            conn,
            run_id="receipt_recovery",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )
        restored = conn.execute(
            """
            SELECT raw_json, status
            FROM analysis_rounds
            WHERE analysis_run_id=? AND lane_id='lab_strategy_agent'
            """,
            (second["analysis_run_id"],),
        ).fetchone()

    assert second["status"] == "pass"
    assert second["recovered_round_count"] == 1
    assert restored is not None
    assert restored["status"] == "completed"
    restored_payload = json.loads(restored["raw_json"])
    assert restored_payload["summary"] == accepted_output["summary"]
    assert restored_payload["_recovery"]["context_id"] == context_id


def test_research_expansion_failed_retry_preserves_last_known_good_lane(
    tmp_path: Path,
    monkeypatch,
) -> None:
    provider_available = {"value": True}

    def changing_provider_lane(**kwargs: Any) -> dict[str, Any]:
        if provider_available["value"]:
            return {
                **dict(kwargs.get("fallback") or {}),
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
                "_quality": {
                    "status": "pass",
                    "semantic_status": "pass",
                    "semantic_score": 0.91,
                },
            }
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {
                "status": "fallback",
                "provider": "dynamic",
                "fallback_used": True,
                "error_type": "http_502",
            },
            "_quality": {"status": "fail", "blockers": ["provider_unavailable"]},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        changing_provider_lane,
    )
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="preserve_expansion", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="preserve_expansion", artifact_dir=tmp_path)
        first = run_research_expansion(
            conn,
            run_id="preserve_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT ar.raw_json, ar.status, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='lab_strategy_agent'
            """,
            (first["analysis_run_id"],),
        ).fetchone()
        assert row is not None
        last_known_good = json.loads(row["raw_json"])
        # Simulate an evidence-context change without weakening the accepted
        # canonical payload. The next run must attempt a refresh.
        last_known_good["_upstream_lane_digest"] = "stale-checkpoint"
        canonical_path = Path(row["uri"])
        canonical_path.write_text(
            json.dumps(last_known_good, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        conn.execute(
            "UPDATE analysis_rounds SET raw_json=? WHERE analysis_run_id=? AND lane_id='lab_strategy_agent'",
            (
                json.dumps(last_known_good, ensure_ascii=False, sort_keys=True),
                first["analysis_run_id"],
            ),
        )
        conn.commit()

    provider_available["value"] = False
    with _conn(tmp_path) as conn:
        second = run_research_expansion(
            conn,
            run_id="preserve_expansion",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("lab_strategy_agent",),
            ai_mode="dynamic",
        )
        preserved = conn.execute(
            """
            SELECT ar.raw_json, ar.status, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='lab_strategy_agent'
            """,
            (second["analysis_run_id"],),
        ).fetchone()

    assert second["status"] == "blocked_model_unavailable"
    assert preserved is not None
    assert preserved["status"] == "completed"
    assert json.loads(preserved["raw_json"]) == last_known_good
    assert json.loads(Path(preserved["uri"]).read_text(encoding="utf-8")) == last_known_good
    attempt_paths = sorted(
        (tmp_path / "analysis-attempts").rglob("*.blocked_model_unavailable.*.json")
    )
    assert len(attempt_paths) == 1
    attempt = json.loads(attempt_paths[0].read_text(encoding="utf-8"))
    assert attempt["acceptance"]["status"] == "blocked_model_unavailable"
    assert attempt["preserved_last_known_good"] is True


def test_research_invention_checkpoints_and_resumes_completed_lanes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []
    fail_second_lane = {"enabled": True}

    def checkpointing_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        calls.append(lane_id)
        if lane_id == "novelty_gap_miner_agent" and fail_second_lane["enabled"]:
            raise RuntimeError("simulated_invention_termination")
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
        checkpointing_quality_lane,
    )
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="checkpoint_invention", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="checkpoint_invention", artifact_dir=tmp_path)

    with pytest.raises(RuntimeError, match="simulated_invention_termination"):
        with _conn(tmp_path) as conn:
            run_research_invention(
                conn,
                run_id="checkpoint_invention",
                artifact_dir=tmp_path,
                top_clusters=1,
                lanes=("research_problem_reframer_agent", "novelty_gap_miner_agent"),
                ai_mode="dynamic",
            )

    with _conn(tmp_path) as conn:
        persisted = conn.execute(
            "SELECT lane_id, status FROM analysis_rounds WHERE analysis_run_id LIKE 'research_invention_%'"
        ).fetchall()
    assert [(row["lane_id"], row["status"]) for row in persisted] == [
        ("research_problem_reframer_agent", "completed")
    ]

    calls.clear()
    fail_second_lane["enabled"] = False
    with _conn(tmp_path) as conn:
        result = run_research_invention(
            conn,
            run_id="checkpoint_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("research_problem_reframer_agent", "novelty_gap_miner_agent"),
            ai_mode="dynamic",
        )
    assert result["resumed_round_count"] == 1
    assert calls == ["novelty_gap_miner_agent"]


def test_research_invention_invalidates_completed_lane_when_context_digest_changes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []

    def accepted_lane(**kwargs: Any) -> dict[str, Any]:
        calls.append(str(kwargs["agent_id"]))
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.93,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
        accepted_lane,
    )
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(
            conn,
            run_id="refresh_invention",
            artifact_dir=tmp_path,
            max_documents=10,
        )
        assign_topics_and_backfill(
            conn,
            run_id="refresh_invention",
            artifact_dir=tmp_path,
        )
        first = run_research_invention(
            conn,
            run_id="refresh_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("research_problem_reframer_agent",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT raw_json
            FROM analysis_rounds
            WHERE analysis_run_id=? AND lane_id='research_problem_reframer_agent'
            """,
            (first["analysis_run_id"],),
        ).fetchone()
        assert row is not None
        stale_payload = json.loads(row["raw_json"])
        stale_payload["_context_digest"] = "stale-context"
        conn.execute(
            """
            UPDATE analysis_rounds SET raw_json=?
            WHERE analysis_run_id=? AND lane_id='research_problem_reframer_agent'
            """,
            (
                json.dumps(stale_payload, ensure_ascii=False, sort_keys=True),
                first["analysis_run_id"],
            ),
        )
        conn.commit()

    calls.clear()
    with _conn(tmp_path) as conn:
        second = run_research_invention(
            conn,
            run_id="refresh_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("research_problem_reframer_agent",),
            ai_mode="dynamic",
        )

    assert second["resumed_round_count"] == 0
    assert calls == ["research_problem_reframer_agent"]


def test_daily_heavy_checkpoints_and_resumes_completed_lanes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []
    fail_second_lane = {"enabled": True}

    def checkpointing_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        calls.append(lane_id)
        if lane_id == "paper_research_agent" and fail_second_lane["enabled"]:
            raise RuntimeError("simulated_daily_termination")
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        checkpointing_quality_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="checkpoint_daily", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="checkpoint_daily", artifact_dir=tmp_path)

    with pytest.raises(RuntimeError, match="simulated_daily_termination"):
        with _conn(tmp_path) as conn:
            run_daily_heavy_analysis(
                conn,
                run_id="checkpoint_daily",
                artifact_dir=tmp_path,
                top_clusters=1,
                lanes=("source_coverage_agent", "paper_research_agent"),
                ai_mode="dynamic",
            )

    with _conn(tmp_path) as conn:
        persisted = conn.execute(
            "SELECT lane_id, status FROM analysis_rounds WHERE analysis_run_id LIKE 'analysis_%'"
        ).fetchall()
    assert [(row["lane_id"], row["status"]) for row in persisted] == [
        ("source_coverage_agent", "completed")
    ]

    calls.clear()
    fail_second_lane["enabled"] = False
    with _conn(tmp_path) as conn:
        result = run_daily_heavy_analysis(
            conn,
            run_id="checkpoint_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("source_coverage_agent", "paper_research_agent"),
            ai_mode="dynamic",
        )
    assert result["resumed_round_count"] == 1
    assert calls.count("source_coverage_agent") == 0
    assert calls.count("paper_research_agent") == 1


def test_daily_heavy_resume_clears_stale_finished_at_while_running(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def passing_lane(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.91,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        passing_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="resume_timestamp_daily", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="resume_timestamp_daily", artifact_dir=tmp_path)
        first = run_daily_heavy_analysis(
            conn,
            run_id="resume_timestamp_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("source_coverage_agent",),
            ai_mode="dynamic",
        )
        completed = conn.execute(
            "SELECT status, finished_at FROM analysis_runs WHERE id=?",
            (first["analysis_run_id"],),
        ).fetchone()
        assert completed is not None
        assert completed["finished_at"]

    def fail_new_lane(**kwargs: Any) -> dict[str, Any]:
        if kwargs.get("agent_id") == "paper_research_agent":
            raise RuntimeError("simulated_resume_termination")
        return passing_lane(**kwargs)

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        fail_new_lane,
    )
    with pytest.raises(RuntimeError, match="simulated_resume_termination"):
        with _conn(tmp_path) as conn:
            run_daily_heavy_analysis(
                conn,
                run_id="resume_timestamp_daily",
                artifact_dir=tmp_path,
                top_clusters=1,
                lanes=("source_coverage_agent", "paper_research_agent"),
                ai_mode="dynamic",
            )

    with _conn(tmp_path) as conn:
        resumed = conn.execute(
            "SELECT status, finished_at FROM analysis_runs WHERE id=?",
            (first["analysis_run_id"],),
        ).fetchone()
    assert resumed is not None
    assert resumed["status"] == "running"
    assert resumed["finished_at"] is None


@pytest.mark.parametrize(
    ("runner", "provider_patch", "lane_id"),
    [
        (
            run_research_expansion,
            "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
            "lab_strategy_agent",
        ),
        (
            run_research_invention,
            "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
            "research_problem_reframer_agent",
        ),
    ],
)
def test_research_stage_resume_clears_stale_finished_at_while_running(
    tmp_path: Path,
    monkeypatch,
    runner,
    provider_patch: str,
    lane_id: str,
) -> None:
    run_id = f"resume_timestamp_{lane_id}"
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id=run_id, artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id=run_id, artifact_dir=tmp_path)
        first = runner(
            conn,
            run_id=run_id,
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=(),
            ai_mode="dynamic",
        )
        completed = conn.execute(
            "SELECT status, finished_at FROM analysis_runs WHERE id=?",
            (first["analysis_run_id"],),
        ).fetchone()
        assert completed is not None
        assert completed["finished_at"]

    def terminate_resume(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("simulated_research_stage_resume_termination")

    monkeypatch.setattr(provider_patch, terminate_resume)
    with pytest.raises(RuntimeError, match="simulated_research_stage_resume_termination"):
        with _conn(tmp_path) as conn:
            runner(
                conn,
                run_id=run_id,
                artifact_dir=tmp_path,
                top_clusters=1,
                lanes=(lane_id,),
                ai_mode="dynamic",
            )

    with _conn(tmp_path) as conn:
        resumed = conn.execute(
            "SELECT status, finished_at FROM analysis_runs WHERE id=?",
            (first["analysis_run_id"],),
        ).fetchone()
    assert resumed is not None
    assert resumed["status"] == "running"
    assert resumed["finished_at"] is None


def test_daily_heavy_recovers_accepted_receipt_when_evidence_remains_current(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured_call: dict[str, Any] = {}

    def accepted_quality_lane(**kwargs: Any) -> dict[str, Any]:
        if kwargs.get("agent_id") == "synthesis_forecast_agent":
            captured_call.update(kwargs)
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.94,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        accepted_quality_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="receipt_daily", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="receipt_daily", artifact_dir=tmp_path)
        first = run_daily_heavy_analysis(
            conn,
            run_id="receipt_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("synthesis_forecast_agent",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT ar.raw_json, ar.topic_id, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='synthesis_forecast_agent'
            """,
            (first["analysis_run_id"],),
        ).fetchone()
        assert row is not None
        accepted_output = json.loads(row["raw_json"])
        topic_id = str(row["topic_id"])
        current_evidence_id = str(
            conn.execute("SELECT id FROM normalized_events ORDER BY id LIMIT 1").fetchone()[0]
        )
        accepted_output["evidence"] = [{"evidence_id": current_evidence_id}]

        shared_context = build_agent_shared_context(
            agent_id="synthesis_forecast_agent",
            task=str(captured_call["task"]),
            run_id="receipt_daily",
            evidence_pack=dict(captured_call["evidence_pack"]),
            output_contract=dict(captured_call["output_contract"]),
        )
        context_id = str(shared_context["context_id"])
        execution_signature = dict(shared_context["execution_signature"])

        def receipt_digest(value: Any) -> str:
            encoded = json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()

        context_path = tmp_path / "agent-shared-context" / f"{context_id}.json"
        context_path.parent.mkdir(parents=True, exist_ok=True)
        context_path.write_text(
            json.dumps(shared_context, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        receipt_path = tmp_path / "agent-primary-results" / context_id / "attempt-1.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "context_id": context_id,
                    "attempt": 1,
                    "input_sha256": "fixture-input",
                    "output_sha256": receipt_digest(accepted_output),
                    "execution_signature_sha256": receipt_digest(execution_signature),
                    "quality_disposition": "accepted",
                    "privacy_scope": "public",
                    "export_policy": "non_exportable",
                    "completed_at": utc_now(),
                    "output": accepted_output,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        stale_payload = {
            "topic_id": topic_id,
            "lane_id": "synthesis_forecast_agent",
            "summary": "stale provider fallback",
            "_context_digest": "stale-context",
            "_ai": {"status": "fallback", "provider": "dynamic", "fallback_used": True},
            "_quality": {"status": "fail", "blockers": ["provider_unavailable"]},
        }
        conn.execute(
            """
            UPDATE analysis_rounds
            SET status='blocked_model_unavailable', raw_json=?
            WHERE analysis_run_id=? AND lane_id='synthesis_forecast_agent'
            """,
            (json.dumps(stale_payload, sort_keys=True), first["analysis_run_id"]),
        )
        Path(row["uri"]).write_text(
            json.dumps(stale_payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        conn.commit()

    def must_not_call_provider(**kwargs: Any) -> dict[str, Any]:
        if kwargs.get("agent_id") == "synthesis_forecast_agent":
            raise AssertionError("compatible accepted receipt should be recovered before provider call")
        return accepted_quality_lane(**kwargs)

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        must_not_call_provider,
    )
    with _conn(tmp_path) as conn:
        second = run_daily_heavy_analysis(
            conn,
            run_id="receipt_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("synthesis_forecast_agent",),
            ai_mode="dynamic",
        )
        restored = conn.execute(
            """
            SELECT raw_json, status
            FROM analysis_rounds
            WHERE analysis_run_id=? AND lane_id='synthesis_forecast_agent'
            """,
            (second["analysis_run_id"],),
        ).fetchone()

    assert second["recovered_round_count"] == 1
    assert restored is not None
    assert restored["status"] == "completed"
    restored_payload = json.loads(restored["raw_json"])
    assert restored_payload["summary"] == accepted_output["summary"]
    assert restored_payload["_recovery"]["context_id"] == context_id


def test_daily_heavy_does_not_recover_pre_experiment_receipt_for_post_experiment_review(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    run_id = "phase_bound_daily_receipt"
    lane_id = "synthesis_forecast_agent"

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id=run_id, artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id=run_id, artifact_dir=tmp_path)
        topic = _select_topics(conn, limit=1)[0]
        context = _topic_context(conn, str(topic["id"]))
        context["analysis_phase"] = "pre_experiment"
        context["research_actions"] = {}
        context["experiment_results"] = {}
        fallback = _lane_payload(topic, context, lane_id)
        evidence_pack = _daily_lane_evidence_pack(
            topic=topic,
            context=context,
            lane_id=lane_id,
            fallback=fallback,
        )
        shared_context = build_agent_shared_context(
            agent_id=lane_id,
            task=_daily_lane_task(lane_id, "pre_experiment"),
            run_id=run_id,
            evidence_pack=evidence_pack,
            output_contract=_daily_lane_contract(lane_id),
        )
        accepted_output = _accepted_live_daily_lane(
            agent_id=lane_id,
            fallback=fallback,
            evidence_pack=evidence_pack,
        )
        accepted_output.setdefault("topic_id", str(topic["id"]))
        accepted_output.setdefault("topic_title", str(topic["title"]))
        accepted_output["lane_id"] = lane_id

    def receipt_digest(value: Any) -> str:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    context_id = str(shared_context["context_id"])
    context_path = tmp_path / "agent-shared-context" / f"{context_id}.json"
    context_path.parent.mkdir(parents=True, exist_ok=True)
    context_path.write_text(
        json.dumps(shared_context, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    receipt_path = tmp_path / "agent-primary-results" / context_id / "attempt-1.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "context_id": context_id,
                "attempt": 1,
                "input_sha256": "fixture-input",
                "output_sha256": receipt_digest(accepted_output),
                "execution_signature_sha256": receipt_digest(
                    shared_context["execution_signature"]
                ),
                "quality_disposition": "accepted",
                "privacy_scope": shared_context["privacy_scope"],
                "export_policy": "non_exportable",
                "completed_at": utc_now(),
                "output": accepted_output,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    provider_calls: list[str] = []

    def accepted_post_experiment_lane(**kwargs: Any) -> dict[str, Any]:
        provider_calls.append(str(kwargs["agent_id"]))
        return _accepted_live_daily_lane(**kwargs)

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        accepted_post_experiment_lane,
    )
    with _conn(tmp_path) as conn:
        result = run_daily_heavy_analysis(
            conn,
            run_id=run_id,
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=(lane_id,),
            ai_mode="dynamic",
            analysis_phase="post_experiment",
        )

    assert result["recovered_round_count"] == 0
    assert [agent_id for agent_id in provider_calls if agent_id == lane_id] == [lane_id]


def test_daily_heavy_failed_refresh_preserves_last_known_good_lane(
    tmp_path: Path,
    monkeypatch,
) -> None:
    provider_available = {"value": True}

    def changing_provider_lane(**kwargs: Any) -> dict[str, Any]:
        if provider_available["value"]:
            return {
                **dict(kwargs.get("fallback") or {}),
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
                "_quality": {
                    "status": "pass",
                    "semantic_status": "pass",
                    "semantic_score": 0.92,
                },
            }
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {
                "status": "fallback",
                "provider": "dynamic",
                "fallback_used": True,
                "error_type": "http_502",
            },
            "_quality": {"status": "fail", "blockers": ["provider_unavailable"]},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        changing_provider_lane,
    )
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="preserve_daily", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="preserve_daily", artifact_dir=tmp_path)
        first = run_daily_heavy_analysis(
            conn,
            run_id="preserve_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("source_coverage_agent",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            """
            SELECT ar.raw_json, ar.status, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='source_coverage_agent'
            """,
            (first["analysis_run_id"],),
        ).fetchone()
        assert row is not None
        last_known_good = json.loads(row["raw_json"])
        last_known_good["_context_digest"] = "stale-context"
        canonical_path = Path(row["uri"])
        canonical_path.write_text(
            json.dumps(last_known_good, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        conn.execute(
            """
            UPDATE analysis_rounds SET raw_json=?
            WHERE analysis_run_id=? AND lane_id='source_coverage_agent'
            """,
            (
                json.dumps(last_known_good, ensure_ascii=False, sort_keys=True),
                first["analysis_run_id"],
            ),
        )
        conn.commit()

    provider_available["value"] = False
    with _conn(tmp_path) as conn:
        second = run_daily_heavy_analysis(
            conn,
            run_id="preserve_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            lanes=("source_coverage_agent",),
            ai_mode="dynamic",
        )
        preserved = conn.execute(
            """
            SELECT ar.raw_json, ar.status, a.uri
            FROM analysis_rounds ar
            JOIN artifacts a ON a.id = ar.artifact_id
            WHERE ar.analysis_run_id=? AND ar.lane_id='source_coverage_agent'
            """,
            (second["analysis_run_id"],),
        ).fetchone()

    assert second["status"] == "blocked_model_unavailable"
    assert preserved is not None
    assert preserved["status"] == "completed"
    assert json.loads(preserved["raw_json"]) == last_known_good
    assert json.loads(Path(preserved["uri"]).read_text(encoding="utf-8")) == last_known_good
    attempt_paths = sorted(
        (tmp_path / "analysis-attempts").rglob("*.blocked_model_unavailable.*.json")
    )
    assert len(attempt_paths) == 1
    attempt = json.loads(attempt_paths[0].read_text(encoding="utf-8"))
    assert attempt["stage"] == "daily_heavy"
    assert attempt["preserved_last_known_good"] is True


def test_dynamic_research_invention_does_not_persist_fallback_ideas_or_blueprints(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fallback_quality_lane(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "fallback", "provider": "cpa_chatgpt"},
            "_quality": {
                "status": "fail",
                "score": 0.49,
                "blockers": ["ai_execution_not_completed:fallback"],
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
        fallback_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="fallback_invention", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="fallback_invention", artifact_dir=tmp_path)
        run_research_expansion(
            conn,
            run_id="fallback_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
        )
        before_tasks = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0]

        result = run_research_invention(
            conn,
            run_id="fallback_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="dynamic",
        )

        round_statuses = {
            row[0]
            for row in conn.execute(
                "SELECT status FROM analysis_rounds WHERE analysis_run_id = ?",
                (result["analysis_run_id"],),
            ).fetchall()
        }
        idea_count = conn.execute("SELECT COUNT(*) FROM research_ideas").fetchone()[0]
        blueprint_count = conn.execute("SELECT COUNT(*) FROM experiment_blueprints").fetchone()[0]
        after_tasks = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0]

    assert result["status"] == "blocked_model_unavailable"
    assert result["accepted_round_count"] == 0
    assert result["blocked_round_count"] == result["round_count"]
    assert round_statuses == {"blocked_model_unavailable"}
    assert idea_count == 0
    assert blueprint_count == 0
    assert after_tasks == before_tasks


def test_dynamic_research_invention_persists_core_lanes_without_optional_fallback_content(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def mixed_quality_lane(**kwargs: Any) -> dict[str, Any]:
        lane_id = str(kwargs["agent_id"])
        if lane_id == "personal_research_advisor_agent":
            return {
                **dict(kwargs.get("fallback") or {}),
                "_ai": {"status": "fallback", "provider": "cpa_chatgpt"},
                "_quality": {
                    "status": "fail",
                    "score": 0.49,
                    "blockers": ["ai_execution_not_completed:fallback"],
                },
            }
        payloads = {
            "research_problem_reframer_agent": {
                "research_question": "Can evidence-bound agent loops improve kernel optimization without changing the baseline?",
                "why_this_is_research": "It separates search policy, verifier quality, and benchmark integrity.",
            },
            "novelty_gap_miner_agent": {
                "gaps": ["No controlled comparison isolates verifier quality."],
                "ignored_variables": ["baseline identity"],
                "unresolved_questions": ["Which loop component explains the measured gain?"],
            },
            "method_transfer_agent": {
                "method_transfer_candidates": [
                    {
                        "method": "evidence-bound optimization loop",
                        "target_domain": "compiler autotuning",
                        "how_to_try": "Hold workloads fixed and ablate coder, verifier, and search budget.",
                    }
                ],
                "method_patterns": [
                    {
                        "name": "evidence_bound_optimization",
                        "pattern_type": "agent_research_loop",
                        "description": "Keep objective, baseline, evidence, and promotion decision immutable per run.",
                    }
                ],
            },
            "experiment_designer_agent": {
                "invention_hypotheses": [
                    {
                        "title": "Independent verification reduces false promotion",
                        "claim": "A verifier using immutable acceptance criteria rejects more invalid speedups.",
                        "predicted_observation": "False promotions fall while valid wins remain reproducible.",
                        "disconfirming_evidence": "The verifier changes neither false promotions nor reproducibility.",
                        "evidence_ids": [],
                    }
                ],
                "experiment_blueprints": [
                    {
                        "tier": "smoke_test",
                        "title": "Verifier ablation",
                        "dataset": "Three fixed FlashInfer workloads",
                        "code_plan": "Run identical candidates with and without an independent verifier.",
                        "compute_estimate": "One local GPU hour",
                        "evaluation_metric": "False-promotion rate and baseline-relative latency",
                        "falsification_criteria": "No reduction in false promotion under fixed workloads.",
                    }
                ],
            },
            "implementation_architect_agent": {
                "build_path": ["Freeze task contract", "Run candidate loop", "Verify against immutable baseline"],
                "components": ["task contract", "coder", "verifier", "result ledger"],
                "interfaces": ["candidate JSONL", "verification JSON", "decision JSON"],
            },
            "scientific_skeptic_agent": {
                "failure_modes": [
                    {
                        "mode": "baseline drift",
                        "test": "Hash the baseline and workload set before every candidate run.",
                    }
                ],
                "falsifiability_review": "The claim is falsifiable through a pre-registered verifier ablation.",
            },
        }
        return {
            "topic_id": "fixture-topic",
            "topic_title": "Fixture topic",
            "lane_id": lane_id,
            "summary": f"Accepted {lane_id}",
            **payloads[lane_id],
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.92,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
        mixed_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="partial_invention", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="partial_invention", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="partial_invention", artifact_dir=tmp_path, top_clusters=1)

        result = run_research_invention(
            conn,
            run_id="partial_invention",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="dynamic",
        )

        idea_row = conn.execute("SELECT idea_json FROM research_ideas LIMIT 1").fetchone()
        blueprint_row = conn.execute("SELECT blueprint_json FROM experiment_blueprints LIMIT 1").fetchone()

    assert result["status"] == "partial_quality_failure"
    assert result["accepted_topic_count"] == 1
    assert result["partial_topic_count"] == 1
    assert result["research_idea_count"] == 1
    assert result["experiment_blueprint_count"] == 1
    assert idea_row is not None
    idea = json.loads(idea_row[0])
    assert idea["invention_hypotheses"][0]["title"] == "Independent verification reduces false promotion"
    assert idea["personal_research_fit"] == {}
    assert idea["_formal_readiness"]["status"] == "candidate_partial_review"
    assert idea["_formal_readiness"]["missing_optional_lanes"] == ["personal_research_advisor_agent"]
    assert "This can become a concrete personal research loop" not in json.dumps(idea, ensure_ascii=False)
    assert blueprint_row is not None
    assert json.loads(blueprint_row[0])["title"] == "Verifier ablation"


def test_dynamic_daily_heavy_keeps_failed_ai_lanes_in_backlog_not_formal_research(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fallback_quality_lane(**kwargs: Any) -> dict[str, Any]:
        return {
            **dict(kwargs.get("fallback") or {}),
            "_ai": {"status": "fallback", "provider": "cpa_chatgpt"},
            "_quality": {
                "status": "fail",
                "score": 0.49,
                "blockers": ["ai_execution_not_completed:fallback"],
            },
        }

    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        fallback_quality_lane,
    )

    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, tmp_path, with_document=True)
        ensure_source_documents(conn, run_id="fallback_daily", artifact_dir=tmp_path, max_documents=10)
        assign_topics_and_backfill(conn, run_id="fallback_daily", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="fallback_daily", artifact_dir=tmp_path, top_clusters=1)
        run_research_invention(conn, run_id="fallback_daily", artifact_dir=tmp_path, top_clusters=1)

        result = run_daily_heavy_analysis(
            conn,
            run_id="fallback_daily",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="dynamic",
        )

        artifact_rows = conn.execute(
            "SELECT status, quality_json FROM analysis_artifacts WHERE analysis_run_id = ?",
            (result["analysis_run_id"],),
        ).fetchall()
        round_statuses = {
            row[0]
            for row in conn.execute(
                "SELECT status FROM analysis_rounds WHERE analysis_run_id = ?",
                (result["analysis_run_id"],),
            ).fetchall()
        }
        forecasts = conn.execute(
            "SELECT COUNT(*) FROM forecast_items WHERE analysis_run_id = ?",
            (result["analysis_run_id"],),
        ).fetchone()[0]

    assert result["status"] == "blocked_model_unavailable"
    assert result["analysis_artifact_count"] == 0
    assert result["diagnostic_artifact_count"] >= 1
    assert result["topic_artifact_count"] == (
        result["analysis_artifact_count"] + result["diagnostic_artifact_count"]
    )
    assert result["blocked_topic_count"] >= 1
    assert round_statuses == {"blocked_model_unavailable"}
    assert forecasts == 0
    assert artifact_rows
    assert {row["status"] for row in artifact_rows} == {"backlog"}
    blockers = set(json.loads(artifact_rows[0]["quality_json"])["blockers"])
    assert "required_ai_lane_not_accepted:synthesis_forecast_agent" in blockers
    assert "required_ai_lane_not_accepted:skeptical_qa_agent" in blockers


def test_official_collector_writes_markdown_artifact_for_document_grounding(tmp_path: Path, monkeypatch) -> None:
    plan_path = tmp_path / "official-plan.yaml"
    plan_path.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "openai_grounding_fixture",
                        "source_id": "src_openai_research",
                        "url": "https://openai.com/research/grounding-fixture",
                        "section": "research_labs",
                        "type": "analysis_card",
                        "topic_ids": ["topic_agent_runtime"],
                        "org_ids": [],
                        "priority": "critical",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        html_dir.mkdir(parents=True, exist_ok=True)
        html_path = html_dir / f"{stem}.html"
        html_path.write_text("<p>Grounded article body for analysis artifact testing.</p>", encoding="utf-8")
        return {
            "url": url,
            "title": "Grounded official research article",
            "summary": "Official summary for grounded analysis.",
            "excerpt": "Grounded article body for analysis artifact testing. It should become a markdown source artifact and then a document chunk.",
            "published_at": "2026-06-08T00:00:00Z",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_page",
        }

    monkeypatch.setattr("getinfo.collectors.official_sources.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        _seed_source(conn)
        result = collect_official_plan_events(conn, artifact_dir=tmp_path, plan_path=plan_path)
        grounding = ensure_source_documents(conn, run_id="official_grounding_test", artifact_dir=tmp_path, max_documents=10)
        artifact_count = conn.execute(
            "SELECT COUNT(*) FROM artifacts WHERE media_type='text/markdown' AND artifact_type='source_markdown'"
        ).fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]

    assert result["event_count"] == 1
    assert artifact_count == 1
    assert grounding["document_count"] == 1
    assert grounding["chunk_count"] >= 1
    assert chunk_count >= 1


def test_research_invention_turns_formal_reasoning_signal_into_experiments(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_source(conn, "src_formal_reasoning")
        insert_raw_normalized_event(
            conn,
            source_id="src_formal_reasoning",
            url="https://openai.com/research/first-proof-submissions",
            title="First proof submissions with long-horizon reasoning",
            normalized={
                "title": "First proof submissions with long-horizon reasoning",
                "summary": "A formal reasoning signal about proof search, verification, and generalization beyond memorized examples.",
                "section": "research_labs",
                "priority": "p0",
                "commentary_source": False,
                "topic_ids": ["topic_formal_reasoning", "topic_research_workflow"],
                "published_at": "2026-06-04T00:00:00Z",
                "fingerprint": "https://openai.com/research/first-proof-submissions",
            },
            raw_payload={"fixture": "formal_reasoning"},
            provenance={"collector": "fixture", "source_id": "src_formal_reasoning"},
            canonical_url="https://openai.com/research/first-proof-submissions",
            event_key="https://openai.com/research/first-proof-submissions",
        )
        build_candidate_queue(conn)
        score_candidates(conn, run_id="formal_reasoning_test", limit=100)
        assign_topics_and_backfill(conn, run_id="formal_reasoning_test", artifact_dir=tmp_path)
        run_research_expansion(conn, run_id="formal_reasoning_test", artifact_dir=tmp_path, top_clusters=3)

        result = run_research_invention(conn, run_id="formal_reasoning_test", artifact_dir=tmp_path, top_clusters=3)

        idea_row = conn.execute("SELECT idea_json FROM research_ideas LIMIT 1").fetchone()
        blueprint_rows = conn.execute("SELECT blueprint_json FROM experiment_blueprints ORDER BY tier").fetchall()
        invention_task_rows = conn.execute(
            """
            SELECT task_type, query, task_json
            FROM exploration_tasks
            WHERE task_json LIKE '%research_invention%'
            ORDER BY task_type, query
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert idea_row is not None
    idea = json.loads(idea_row[0])
    assert "formal reasoning" in json.dumps(idea, ensure_ascii=False).lower()
    assert len(idea["invention_hypotheses"]) >= 3
    assert "proof" in idea["research_problem_reframe"]["research_question"].lower()
    assert len(blueprint_rows) >= 2
    blueprints = [json.loads(row[0]) for row in blueprint_rows]
    assert {item["tier"] for item in blueprints} >= {"smoke_test", "extension"}
    assert all(item["evaluation_metric"] for item in blueprints)
    assert all(item["evidence_ids"] for item in blueprints)
    assert result["exploration_task_count"] >= 4
    task_types = {row[0] for row in invention_task_rows}
    assert task_types >= {
        "source_document_backfill",
        "research_invention_gap_backfill",
        "hypothesis_falsification_search",
        "experiment_evidence_backfill",
    }
    task_payloads = [json.loads(row[2]) for row in invention_task_rows]
    assert all(payload["generated_by"] == "research_invention" for payload in task_payloads)
    assert all(payload["evidence_ids"] for payload in task_payloads)
    assert all(payload["required_evidence"] for payload in task_payloads)
    assert all(payload["success_criteria"] for payload in task_payloads)
    assert all("exploration.execute" in payload["output_routes"] for payload in task_payloads)


def test_research_expansion_prioritizes_lab_papers_over_commentary(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn)
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_world_models', NULL, 'Learning Interactive World Models',
                    'https://arxiv.org/abs/2606.00042', NULL, 'arXiv', '2026-06-02',
                    NULL, '2606.00042', ?)
            """,
            (
                json.dumps(
                    {
                        "authors": ["Fei-Fei Li", "World Labs Researcher"],
                        "topic_ids": ["topic_ai_for_science", "topic_research_workflow"],
                        "source_route": "arxiv_api",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO labs (id, entity_id, parent_org_entity_id, name, website_url, research_areas_json, raw_json)
            VALUES ('lab_world_labs', NULL, NULL, 'World Labs', 'https://www.worldlabs.ai',
                    '["world models", "spatial intelligence"]', '{}')
            """
        )
        assign_topics_and_backfill(conn, run_id="world_labs_test", artifact_dir=tmp_path)

        result = run_research_expansion(
            conn,
            run_id="world_labs_test",
            artifact_dir=tmp_path,
            top_clusters=3,
        )

        topic_row = conn.execute(
            """
            SELECT ar.raw_json
            FROM analysis_rounds ar
            JOIN analysis_runs runs ON runs.id = ar.analysis_run_id
            WHERE runs.run_id = 'world_labs_test'
              AND ar.lane_id = 'lab_strategy_agent'
            LIMIT 1
            """
        ).fetchone()
        task_row = conn.execute("SELECT task_json FROM exploration_tasks LIMIT 1").fetchone()
        hypothesis_row = conn.execute("SELECT hypothesis_json FROM research_hypotheses LIMIT 1").fetchone()
        synthesis_status = conn.execute(
            """
            SELECT ar.status AS status
            FROM analysis_rounds ar
            JOIN analysis_runs runs ON runs.id = ar.analysis_run_id
            WHERE runs.run_id = 'world_labs_test'
              AND ar.lane_id = 'deep_loop_synthesis_agent'
            LIMIT 1
            """
        ).fetchone()

    assert result["status"] == "partial_quality_failure"
    assert result["round_count"] >= 5
    assert synthesis_status is not None
    assert synthesis_status["status"] == "diagnostic_only"
    assert topic_row is not None
    lab_payload = json.loads(topic_row[0])
    assert lab_payload["evidence_priority"][:2] == ["official/lab/researcher sources", "papers/code"]
    assert "World Labs" in json.dumps(lab_payload, ensure_ascii=False)
    assert task_row is not None
    assert "candidate" in json.loads(task_row[0])["status"]
    assert hypothesis_row is not None
    assert json.loads(hypothesis_row[0])["layer"] in {"inference", "forecast"}


def test_source_coverage_collector_inserts_public_event_and_media(tmp_path: Path, monkeypatch) -> None:
    class Page:
        pass

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        image_path = asset_dir / f"{stem}.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(b"png")
        return {
            "url": url,
            "title": "Developer platform event for AI agents",
            "summary": "A developer event about AI agent infrastructure.",
            "excerpt": "A developer event about AI agent infrastructure.",
            "published_at": "2026-06-04T00:00:00Z",
            "image_path": str(image_path),
            "html_path": str(html_dir / f"{stem}.html"),
            "fetch_method": "fixture_page",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_cloudflare_developers",
            name="Cloudflare Developers",
            source_type="developer_platform",
            platform="cloudflare",
            collector="docs_changelog_events",
            status="candidate",
            tier=2,
            raw={"url": "https://developers.cloudflare.com/"},
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]
        media_count = conn.execute("SELECT COUNT(*) FROM media_assets WHERE media_type = 'evidence_asset'").fetchone()[0]
        normalized = json.loads(conn.execute("SELECT normalized_json FROM normalized_events").fetchone()[0])

    assert result["status"] == "pass"
    assert result["dry_run"] is False
    assert result["source_type_count"] == 1
    assert result["event_source_count"] == 1
    assert result["failed_source_count"] == 0
    assert raw_count == 1
    assert media_count == 1
    assert "topic_developer_platforms" in normalized["topic_ids"]


def test_source_coverage_records_immutable_current_run_capture_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured_body = b"<html><body>direct source body</body></html>"

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_bytes(captured_body)
        return {
            "url": url,
            "title": "Direct public source",
            "summary": "A directly captured public source item.",
            "excerpt": "direct source body",
            "published_at": "2026-07-22T00:00:00Z",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_http",
            "status_code": 200,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_receipt_success",
            name="Receipt Success",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={
                "url": "https://example.com/receipt-success",
                "api_key": "must-not-leak",
            },
        )
        _seed_source_universe_stub(conn, source_id="src_receipt_success")

        first = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_receipt_success",),
            run_id="receipt-run-1",
        )
        second = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_receipt_success",),
            run_id="receipt-run-1",
        )
        receipts = conn.execute(
            "SELECT * FROM source_capture_receipts_v2 WHERE source_id=?",
            ("src_receipt_success",),
        ).fetchall()
        legacy_status = conn.execute(
            "SELECT status FROM sources WHERE id='src_receipt_success'"
        ).fetchone()[0]
        universe_status = conn.execute(
            "SELECT lifecycle_status FROM source_universe_sources WHERE id='src_receipt_success'"
        ).fetchone()[0]
        source_document_records = conn.execute(
            "SELECT COUNT(*) FROM source_document_records_v2 WHERE canonical_url=?",
            ("https://example.com/receipt-success",),
        ).fetchone()[0]
        source_document_versions = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_document_versions_v2 version
            JOIN source_document_records_v2 document ON document.id=version.document_id
            WHERE document.canonical_url=?
            """,
            ("https://example.com/receipt-success",),
        ).fetchone()[0]
        normalized_payload = json.loads(
            conn.execute(
                """
                SELECT normalized_json
                FROM normalized_events ne
                JOIN raw_events re ON re.id=ne.raw_event_id
                WHERE re.source_id='src_receipt_success'
                """
            ).fetchone()[0]
        )

    assert first["capture_receipt_count"] == 1
    assert first["status"] == "pass"
    assert first["health_status"] == "healthy_new"
    assert first["new_document_count"] == 1
    assert first["normalized_events_created"] == 1
    assert first["successful_capture_receipt_count"] == 1
    assert first["failed_capture_receipt_count"] == 0
    assert first["skipped_capture_receipt_count"] == 0
    assert second["capture_receipt_count"] == 0
    assert second["duplicate_capture_receipt_count"] == 1
    assert second["status"] == "pass"
    assert second["health_status"] == "healthy_unchanged"
    assert second["unchanged_document_count"] == 1
    assert second["normalized_events_created"] == 0
    assert second["sources"][0]["status"] == "healthy_unchanged"
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["success"] == 1
    assert receipt["method"] == "fixture_http"
    assert receipt["content_sha256"] == hashlib.sha256(captured_body).hexdigest()
    assert receipt["body_bytes"] == len(captured_body)
    assert receipt["status_code"] == 200
    assert receipt["error_type"] is None
    assert receipt["privacy_scope"] == "public"
    raw_metadata = json.loads(receipt["raw_json"])
    assert raw_metadata["run_id"] == "receipt-run-1"
    assert raw_metadata["item_url"] == "https://example.com/receipt-success"
    assert "must-not-leak" not in receipt["raw_json"]
    assert legacy_status == "candidate"
    assert universe_status == "candidate"
    assert source_document_records == 1
    assert source_document_versions == 1
    assert normalized_payload["source_document_record_id"].startswith("source_document_v2_")
    assert normalized_payload["source_document_version_id"].startswith("source_document_version_")


def test_source_coverage_records_attributable_failure_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_collect_page(*_args, **_kwargs):
        raise TimeoutError("upstream timed out")

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_receipt_failure",
            name="Receipt Failure",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="probation",
            raw={"url": "https://example.com/receipt-failure"},
        )
        _seed_source_universe_stub(
            conn,
            source_id="src_receipt_failure",
            lifecycle_status="probation",
        )

        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_receipt_failure",),
            run_id="receipt-run-failure",
        )
        receipt = conn.execute(
            "SELECT * FROM source_capture_receipts_v2 WHERE source_id='src_receipt_failure'"
        ).fetchone()
        universe_status = conn.execute(
            "SELECT lifecycle_status FROM source_universe_sources WHERE id='src_receipt_failure'"
        ).fetchone()[0]

    assert result["capture_receipt_count"] == 1
    assert result["successful_capture_receipt_count"] == 0
    assert result["failed_capture_receipt_count"] == 1
    assert receipt["success"] == 0
    assert receipt["body_bytes"] == 0
    assert receipt["content_sha256"] is None
    assert receipt["error_type"] == "TimeoutError"
    assert json.loads(receipt["raw_json"])["run_id"] == "receipt-run-failure"
    assert universe_status == "probation"


def test_source_coverage_does_not_promote_error_page_as_success(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        return {
            "url": url,
            "title": "Access denied",
            "summary": "Access denied",
            "excerpt": "",
            "published_at": "",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fixture_http",
            "status_code": 403,
            "error": "HTTP Error 403: Forbidden",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_receipt_http_error",
            name="Receipt HTTP Error",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="probation",
            raw={"url": "https://example.com/receipt-http-error"},
        )
        _seed_source_universe_stub(
            conn,
            source_id="src_receipt_http_error",
            lifecycle_status="probation",
        )

        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_receipt_http_error",),
            run_id="receipt-run-http-error",
        )
        event_count = conn.execute(
            "SELECT COUNT(*) FROM raw_events WHERE source_id='src_receipt_http_error'"
        ).fetchone()[0]
        receipt = conn.execute(
            "SELECT * FROM source_capture_receipts_v2 WHERE source_id='src_receipt_http_error'"
        ).fetchone()

    assert result["event_count"] == 0
    assert result["status"] == "failed"
    assert result["health_status"] == "failed_transport_or_capture"
    assert result["failed_source_count"] == 1
    assert result["successful_capture_receipt_count"] == 0
    assert result["failed_capture_receipt_count"] == 1
    assert event_count == 0
    assert receipt["success"] == 0
    assert receipt["status_code"] == 403
    assert receipt["error_type"] == "http_error"


def test_source_coverage_does_not_misclassify_a_long_security_article_as_a_block_page(
    tmp_path: Path,
    monkeypatch,
) -> None:
    article_text = (
        "Cloud security agents need reproducible policy evaluation, benchmark fixtures, "
        "and independent audit evidence. "
        * 90
    ) + (
        "The article later explains how an access denied response should be represented "
        "as an observable outcome rather than silently retried."
    )

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(
            f"<html><head><title>Agent security evaluation</title></head>"
            f"<body><article>{article_text}</article></body></html>",
            encoding="utf-8",
        )
        return {
            "url": url,
            "title": "Agent security evaluation",
            "summary": "A full technical article about evaluating security agents.",
            "published_at": "2026-08-09T00:00:00Z",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_http",
            "status_code": 200,
            "error": None,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_long_security_article",
            name="Long Security Article",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            raw={"url": "https://example.com/security-agent-evaluation"},
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_long_security_article",),
            run_id="long-security-article-run",
        )
        event_count = conn.execute(
            "SELECT COUNT(*) FROM raw_events WHERE source_id='src_long_security_article'"
        ).fetchone()[0]

    assert result["status"] == "pass"
    assert result["full_capture_ok_count"] == 1
    assert result["rejected_count"] == 0
    assert event_count == 1


def test_source_coverage_uses_a_provenance_marked_reader_only_after_official_feed_discovery(
    tmp_path: Path,
    monkeypatch,
) -> None:
    canonical_url = "https://openai.example/index/frontier-research-update"
    official_feed = f"""
    <rss><channel><item>
      <title>Frontier research update</title>
      <link>{canonical_url}</link>
      <description>Official feed excerpt for the current research update.</description>
      <pubDate>Sun, 09 Aug 2026 10:00:00 GMT</pubDate>
    </item></channel></rss>
    """
    reader_body = (
        "The official article describes the research objective, method, evaluation, "
        "limitations, and links to the underlying technical artifacts. "
        * 20
    )
    reader_markdown = (
        "Title: Frontier research update\n\n"
        f"URL Source: {canonical_url}\n\n"
        f"Markdown Content:\n{reader_body}\n"
    )
    requested: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> str:
        requested.append(url)
        if url == "https://openai.example/news/rss.xml":
            return official_feed
        if url == f"https://r.jina.ai/{canonical_url}":
            return reader_markdown
        raise AssertionError(f"unexpected fetch: {url}")

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        assert url == canonical_url
        return {
            "url": url,
            "title": "Access denied",
            "summary": "Access denied",
            "published_at": "",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fixture_http",
            "status_code": 403,
            "error": "HTTP Error 403: Forbidden",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_public_url_text", fake_fetch)
    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_official_reader_fallback",
            name="Official Reader Fallback",
            source_type="official_blog",
            platform="web",
            collector="official_blog",
            status="candidate",
            tier=1,
            raw={
                "url": "https://openai.example/news/",
                "feed_url": "https://openai.example/news/rss.xml",
                "public_reader_fallback": "jina_ai",
                "public_reader_min_chars": 1_000,
            },
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("official_blog",),
            source_ids=("src_official_reader_fallback",),
            run_id="official-reader-fallback-run",
        )
        event = conn.execute(
            """
            SELECT re.url, re.raw_json, re.provenance_json
            FROM raw_events re
            WHERE re.source_id='src_official_reader_fallback'
            """
        ).fetchone()
        version = conn.execute(
            """
            SELECT version.object_path
            FROM source_document_versions_v2 version
            JOIN source_document_records_v2 document ON document.id=version.document_id
            WHERE document.source_id='src_official_reader_fallback'
            """
        ).fetchone()

    raw_payload = json.loads(event["raw_json"])
    provenance = json.loads(event["provenance_json"])
    stored_text = (tmp_path / "source-objects" / version["object_path"]).read_text(encoding="utf-8")
    transport = raw_payload["item"]["raw"]["capture_transport"]

    assert result["status"] == "pass"
    assert result["full_capture_ok_count"] == 1
    assert event["url"] == canonical_url
    assert requested == [
        "https://openai.example/news/rss.xml",
        f"https://r.jina.ai/{canonical_url}",
    ]
    assert transport["authority_url"] == canonical_url
    assert transport["retrieval_url"] == f"https://r.jina.ai/{canonical_url}"
    assert transport["authority"] == "official_canonical_source"
    assert transport["transport"] == "third_party_public_reader"
    assert provenance["capture_completeness"] == "fulltext_reader_fallback"
    assert provenance["retrieval_url"] == f"https://r.jina.ai/{canonical_url}"
    assert reader_body.strip() in stored_text


def test_source_coverage_can_archive_a_blocked_official_index_through_opt_in_reader_transport(
    tmp_path: Path,
    monkeypatch,
) -> None:
    canonical_url = "https://official.example/research/"
    reader_body = (
        "The official research index lists current programs, publications, technical "
        "artifacts, and links to the canonical detail pages. "
        * 20
    )
    reader_markdown = (
        "Title: Official Research Index\n\n"
        f"URL Source: {canonical_url}\n\n"
        f"Markdown Content:\n{reader_body}\n"
    )

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        assert url == canonical_url
        return {
            "url": url,
            "title": "Access denied",
            "summary": "Access denied",
            "published_at": "",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fixture_http",
            "status_code": 403,
            "error": "HTTP Error 403: Forbidden",
        }

    def fake_fetch(url: str, **_kwargs: object) -> str:
        assert url == f"https://r.jina.ai/{canonical_url}"
        return reader_markdown

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_public_url_text", fake_fetch)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_official_index_reader_fallback",
            name="Official Research Index",
            source_type="research_page",
            platform="web",
            collector="official_blog",
            status="candidate",
            tier=1,
            raw={
                "url": canonical_url,
                "public_reader_fallback": "jina_ai",
                "public_reader_index_fallback": True,
                "public_reader_min_chars": 1_000,
            },
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("research_page",),
            source_ids=("src_official_index_reader_fallback",),
            run_id="official-index-reader-fallback-run",
        )
        event = conn.execute(
            "SELECT raw_json, provenance_json FROM raw_events WHERE source_id=?",
            ("src_official_index_reader_fallback",),
        ).fetchone()

    assert result["status"] == "pass"
    assert result["full_capture_ok_count"] == 1
    assert event is not None
    raw_payload = json.loads(event["raw_json"])
    provenance = json.loads(event["provenance_json"])
    assert raw_payload["item"]["entry_kind"] == "source_snapshot"
    assert raw_payload["item"]["raw"]["capture_transport"]["authority_url"] == canonical_url
    assert provenance["capture_completeness"] == "fulltext_reader_fallback"
    assert provenance["headline_eligible"] is False


def test_source_coverage_discovers_individual_feed_entries_before_homepage_snapshot(
    tmp_path: Path,
    monkeypatch,
) -> None:
    homepage = """
    <html><head><title>Research Lab News</title>
      <link rel="alternate" type="application/rss+xml" href="/feed.xml">
    </head><body><p>Research lab publication index.</p></body></html>
    """
    feed = """
    <rss><channel>
      <item><title>World model release</title>
        <link>https://example.com/news/world-model-release</link>
        <description>A detailed world model release with evaluation and code.</description>
        <pubDate>Sat, 08 Aug 2026 10:00:00 GMT</pubDate></item>
      <item><title>Agent benchmark update</title>
        <link>https://example.com/news/agent-benchmark</link>
        <description>A reproducible benchmark update with baselines and metrics.</description>
        <pubDate>Fri, 07 Aug 2026 10:00:00 GMT</pubDate></item>
    </channel></rss>
    """

    visited: list[str] = []

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        visited.append(url)
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        is_index = url == "https://example.com/news/"
        body = (
            homepage
            if is_index
            else f"<html><body><article>Full original detail body for {url}. "
            "This contains methods, evaluation evidence, limitations, and code links."
            "</article></body></html>"
        )
        html_path.write_text(body, encoding="utf-8")
        return {
            "url": url,
            "title": "Research Lab News" if is_index else f"Detail for {url.rsplit('/', 1)[-1]}",
            "summary": (
                "Research lab publication index."
                if is_index
                else "Full original detail with methods, evaluation evidence, limitations, and code links."
            ),
            "excerpt": body,
            "published_at": "" if is_index else "2026-08-08T10:00:00Z",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_http",
            "status_code": 200,
            "error": None,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    monkeypatch.setattr(
        "getinfo.collectors.source_coverage.fetch_public_url_text",
        lambda url: feed,
    )
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_feed_discovery",
            name="Research Lab News",
            source_type="official_blog",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/news/"},
        )
        _seed_source_universe_stub(conn, source_id="src_feed_discovery")

        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("official_blog",),
            source_ids=("src_feed_discovery",),
            limit_per_source=3,
            run_id="feed-discovery-run",
        )
        urls = [
            row[0]
            for row in conn.execute(
                "SELECT url FROM raw_events WHERE source_id='src_feed_discovery' ORDER BY url"
            ).fetchall()
        ]
        version_paths = [
            row[0]
            for row in conn.execute(
                """
                SELECT version.object_path
                FROM source_document_versions_v2 version
                JOIN source_document_records_v2 document ON document.id=version.document_id
                WHERE document.source_id='src_feed_discovery'
                ORDER BY document.canonical_url
                """
            ).fetchall()
        ]

    assert result["event_count"] == 2
    assert urls == [
        "https://example.com/news/agent-benchmark",
        "https://example.com/news/world-model-release",
    ]
    assert "https://example.com/news/" not in urls
    assert visited == [
        "https://example.com/news/",
        "https://example.com/news/world-model-release",
        "https://example.com/news/agent-benchmark",
    ]
    assert len(version_paths) == 2
    assert all(
        "Full original detail body" in (tmp_path / "source-objects" / path).read_text(encoding="utf-8")
        for path in version_paths
    )


def test_source_coverage_discovers_html_article_cards_before_homepage_snapshot(
    tmp_path: Path,
    monkeypatch,
) -> None:
    homepage = """
    <html><body>
      <nav><a href="/about">About</a></nav>
      <main>
        <article><a href="/news/world-model-release">World model release</a></article>
        <article><a href="/research/agent-memory">Agent memory research update</a></article>
      </main>
    </body></html>
    """
    visited: list[str] = []

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        visited.append(url)
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        is_index = url == "https://example.com/news/"
        title = (
            "Research Lab News"
            if is_index
            else "World model release"
            if "world-model" in url
            else "Agent memory research update"
        )
        body = homepage if is_index else f"<html><body><article>{title}. Detailed methods, measurements, and source evidence.</article></body></html>"
        html_path.write_text(body, encoding="utf-8")
        return {
            "url": url,
            "title": title,
            "summary": "Research index." if is_index else f"{title}. Detailed methods and evidence.",
            "excerpt": body,
            "published_at": "" if is_index else "2026-08-08T00:00:00Z",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_index" if is_index else "fixture_detail",
            "status_code": 200,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_html_card_discovery",
            name="HTML card discovery",
            source_type="official_blog",
            platform="web",
            collector="official_blog",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/news/"},
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("official_blog",),
            source_ids=("src_html_card_discovery",),
            limit_per_source=5,
        )
        event_urls = [
            row[0]
            for row in conn.execute(
                "SELECT url FROM raw_events ORDER BY url"
            ).fetchall()
        ]
        normalized_payloads = [
            json.loads(row[0])
            for row in conn.execute(
                "SELECT normalized_json FROM normalized_events ORDER BY id"
            ).fetchall()
        ]

    assert result["event_count"] == 2
    assert event_urls == [
        "https://example.com/news/world-model-release",
        "https://example.com/research/agent-memory",
    ]
    assert visited[0] == "https://example.com/news/"
    assert set(visited[1:]) == set(event_urls)
    assert all(payload["record_kind"] == "individual_entry" for payload in normalized_payloads)
    assert all(payload["headline_eligible"] is True for payload in normalized_payloads)


def test_source_coverage_reports_zero_yield_when_configured_feed_has_no_entries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text("<html><body><main>Publication index with no item links.</main></body></html>", encoding="utf-8")
        return {
            "url": url,
            "title": "Empty publication index",
            "summary": "No individual entries were exposed.",
            "excerpt": "No individual entries were exposed.",
            "published_at": "",
            "image_path": None,
            "html_path": str(html_path),
            "fetch_method": "fixture_index",
            "status_code": 200,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    monkeypatch.setattr(
        "getinfo.collectors.source_coverage.fetch_public_url_text",
        lambda _url: "<rss><channel></channel></rss>",
    )
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_empty_configured_feed",
            name="Empty configured feed",
            source_type="official_blog",
            platform="web",
            collector="official_blog",
            status="candidate",
            tier=1,
            raw={
                "url": "https://example.com/news/",
                "feed_url": "https://example.com/feed.xml",
            },
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("official_blog",),
            source_ids=("src_empty_configured_feed",),
            run_id="empty-feed-run",
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]

    assert result["event_count"] == 0
    assert result["failed_source_count"] == 1
    assert result["health_status"] == "invalid_zero_yield"
    assert result["sources"][0]["health_status"] == "invalid_zero_yield"
    assert raw_count == 0


def test_source_coverage_recurses_configured_sitemap_indexes_and_fetches_details(
    tmp_path: Path,
    monkeypatch,
) -> None:
    sitemap_index = """
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://example.com/news-sitemap.xml</loc></sitemap>
      <sitemap><loc>https://example.com/docs-sitemap.xml</loc></sitemap>
    </sitemapindex>
    """
    news_sitemap = """
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/news/research-one</loc><lastmod>2026-08-09</lastmod></url>
      <url><loc>https://example.com/news/research-two</loc><lastmod>2026-08-08</lastmod></url>
    </urlset>
    """
    docs_sitemap = """
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/docs/old</loc><lastmod>2025-01-01</lastmod></url>
    </urlset>
    """
    fetched_text: list[str] = []
    captured_details: list[str] = []

    def fake_fetch_text(url: str) -> str:
        fetched_text.append(url)
        if url.endswith("sitemap.xml") and url.count("-") == 0:
            return sitemap_index
        if "news-sitemap" in url:
            return news_sitemap
        return docs_sitemap

    def fake_collect_page(
        url: str,
        *,
        html_dir: Path,
        asset_dir: Path,
        stem: str,
    ) -> dict[str, object]:
        captured_details.append(url)
        html_path = html_dir / f"{stem}.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        body = f"<html><article>Full source evidence for {url} with methods and evaluation.</article></html>"
        html_path.write_text(body, encoding="utf-8")
        return {
            "url": url,
            "title": url.rsplit("/", 1)[-1],
            "summary": "Full source evidence with methods and evaluation.",
            "excerpt": body,
            "published_at": "2026-08-09T00:00:00Z",
            "html_path": str(html_path),
            "fetch_method": "fixture_detail",
            "status_code": 200,
        }

    monkeypatch.setattr(
        "getinfo.collectors.source_coverage.fetch_public_url_text",
        fake_fetch_text,
    )
    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_sitemap_discovery",
            name="Research Sitemap",
            source_type="official_blog",
            platform="web",
            collector="rss_or_sitemap",
            status="candidate",
            tier=1,
            raw={
                "url": "https://example.com/news/",
                "sitemap_url": "https://example.com/sitemap.xml",
                "entry_include": ["/news/"],
            },
        )
        _seed_source_universe_stub(conn, source_id="src_sitemap_discovery")
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("official_blog",),
            source_ids=("src_sitemap_discovery",),
            limit_per_source=2,
            run_id="sitemap-discovery-run",
        )

    assert result["new_document_count"] == 2
    assert fetched_text == [
        "https://example.com/sitemap.xml",
        "https://example.com/news-sitemap.xml",
        "https://example.com/docs-sitemap.xml",
    ]
    assert captured_details == [
        "https://example.com/news/research-one",
        "https://example.com/news/research-two",
    ]


def test_source_coverage_skips_receipt_when_source_universe_fk_is_missing(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        return {
            "url": url,
            "title": "Legacy-only source",
            "summary": "The event remains collectable without a source-universe row.",
            "excerpt": "legacy source content",
            "published_at": "2026-07-22T00:00:00Z",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fixture_http",
            "status_code": 200,
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_legacy_only",
            name="Legacy Only",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            raw={"url": "https://example.com/legacy-only"},
        )

        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_legacy_only",),
            run_id="receipt-run-missing-fk",
        )
        event_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]
        receipt_count = conn.execute("SELECT COUNT(*) FROM source_capture_receipts_v2").fetchone()[0]

    assert result["event_count"] == 1
    assert result["capture_receipt_count"] == 0
    assert result["skipped_capture_receipt_count"] == 1
    assert event_count == 1
    assert receipt_count == 0


def test_source_coverage_collector_can_target_source_ids(tmp_path: Path, monkeypatch) -> None:
    visited: list[str] = []

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        visited.append(url)
        return {
            "url": url,
            "title": f"Targeted source page {len(visited)}",
            "summary": "A targeted source coverage smoke item.",
            "excerpt": "A targeted source coverage smoke item.",
            "published_at": "2026-06-18T00:00:00Z",
            "image_path": None,
            "html_path": str(html_dir / f"{stem}.html"),
            "fetch_method": "fixture_page",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_target_keep",
            name="Target Keep",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/keep"},
        )
        ensure_runtime_source(
            conn,
            source_id="src_target_skip",
            name="Target Skip",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/skip"},
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_platform",),
            source_ids=("src_target_keep",),
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]

    assert result["status"] == "pass"
    assert result["source_ids"] == ["src_target_keep"]
    assert result["source_count"] == 1
    assert result["event_count"] == 1
    assert raw_count == 1
    assert visited == ["https://example.com/keep"]


def test_source_coverage_explicit_ids_can_cross_the_default_type_allowlist(
    tmp_path: Path,
    monkeypatch,
) -> None:
    visited: list[str] = []

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        visited.append(url)
        return {
            "url": url,
            "title": "Explicitly targeted careers entry",
            "summary": "A concrete research engineering role with team and project evidence.",
            "excerpt": "A concrete research engineering role with team and project evidence.",
            "published_at": "2026-08-09T00:00:00Z",
            "image_path": None,
            "html_path": str(html_dir / f"{stem}.html"),
            "fetch_method": "fixture_page",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_explicit_careers",
            name="Explicit Careers",
            source_type="jobs_page",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/careers"},
        )

        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=(),
            source_ids=("src_explicit_careers",),
        )

    assert result["source_count"] == 1
    assert result["event_count"] == 1
    assert visited == ["https://example.com/careers"]


def test_source_coverage_extracts_actionable_opportunity_metadata(tmp_path: Path, monkeypatch) -> None:
    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        return {
            "url": url,
            "title": "AI Student Developer Challenge offers cloud credits",
            "summary": (
                "Applications are now open for university students. Apply by July 15, 2026 "
                "to receive cloud credits, workshops, and prize opportunities for AI agent projects."
            ),
            "excerpt": (
                "The challenge is for students and developers building AI tools. "
                "Participants can register, submit a project, and receive credits."
            ),
            "published_at": "2026-06-10T00:00:00Z",
            "fetch_method": "fixture_page",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_student_ai_challenge",
            name="Student AI Challenge",
            source_type="developer_events",
            platform="web",
            collector="event_page",
            status="candidate",
            tier=2,
            raw={"url": "https://example.com/student-ai-challenge"},
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path,
            source_types=("developer_events",),
        )
        build_candidate_queue(conn)
        score_candidates(conn, run_id="opportunity_rank_test")
        normalized = json.loads(conn.execute("SELECT normalized_json FROM normalized_events").fetchone()[0])
        provenance = json.loads(conn.execute("SELECT provenance_json FROM raw_events").fetchone()[0])
        features = json.loads(
            conn.execute(
                """
                SELECT ss.features_json
                FROM signal_scores ss
                JOIN candidate_items ci ON ci.id = ss.candidate_id
                WHERE ci.ref_type = 'normalized_event'
                LIMIT 1
                """
            ).fetchone()[0]
        )

    assert result["status"] == "pass"
    assert normalized["section"] == "opportunity_watch"
    assert "topic_developer_opportunities" in normalized["topic_ids"]
    assert "topic_learning_opportunities" in normalized["topic_ids"]
    opportunity = normalized["opportunity"]
    assert opportunity["is_opportunity"] is True
    assert opportunity["action_type"] in {"competition_or_challenge", "credits_or_benefit"}
    assert opportunity["urgency"] in {"high", "medium"}
    assert opportunity["action_required"] is True
    assert "students" in opportunity["eligibility"]
    assert "credits" in opportunity["benefits"]
    assert opportunity["deadline_text"]
    assert opportunity["opportunity_score"] >= 70
    assert provenance["opportunity_intelligence"] is True
    assert features["actionability"] >= 0.66


def test_source_coverage_treats_careers_pages_as_hiring_strategy_sources(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_collect_page(
        url: str,
        *,
        html_dir: Path,
        asset_dir: Path,
        stem: str,
    ) -> dict[str, object]:
        return {
            "url": url,
            "title": "Research Engineer, Agent Evaluation",
            "summary": (
                "The frontier models team is hiring a research engineer to build agent "
                "evaluation infrastructure. Applications are open in San Francisco."
            ),
            "excerpt": (
                "The role develops long-horizon agent benchmarks, tool-use evaluation, "
                "and reliability experiments with research scientists."
            ),
            "published_at": "2026-08-09T00:00:00Z",
            "fetch_method": "fixture_careers_page",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_frontier_lab_careers",
            name="Frontier Lab Careers",
            source_type="jobs_page",
            platform="web",
            collector="careers_page",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/careers/agent-evaluation"},
        )
        result = collect_source_coverage(conn, artifact_dir=tmp_path)
        normalized = json.loads(
            conn.execute("SELECT normalized_json FROM normalized_events").fetchone()[0]
        )

    assert result["source_count"] == 1
    assert result["health_status"] == "healthy_new"
    assert normalized["section"] == "hiring_strategy"
    assert "topic_lab_resource_allocation" in normalized["topic_ids"]
    assert "topic_agent_runtime" in normalized["topic_ids"]
    assert normalized["opportunity"]["action_required"] is True


def test_daily_heavy_contract_full_source_mocked_path(tmp_path: Path, monkeypatch) -> None:
    # This test exercises the mocked research pipeline, not host disk policy.
    # Keep production storage guards enabled while isolating the fixture from
    # whatever utilization the developer machine happens to have.
    monkeypatch.setenv("GETINFO_DISK_CRITICAL_PERCENT", "100")
    monkeypatch.setenv("GETINFO_DISK_MIN_FREE_GIB", "0")
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", "ab" * 32)
    monkeypatch.setenv("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", "0")
    monkeypatch.setattr(
        "getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent",
        _accepted_live_daily_lane,
    )

    def accepted_fixture_research_lane(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs.get("agent_id") or "")
        payload = json.loads(json.dumps(dict(kwargs.get("fallback") or {})))
        evidence_pack = kwargs.get("evidence_pack") or {}
        deterministic = evidence_pack.get("deterministic_invention") or {}
        question = str(
            (deterministic.get("research_problem_reframe") or {}).get(
                "research_question"
            )
            or (payload.get("research_problem_reframe") or {}).get(
                "research_question"
            )
            or payload.get("research_question")
            or "Can the evidence-bound intervention improve the frozen outcome?"
        )

        if agent_id == "experiment_designer_agent":
            hypotheses = [
                {**item, "id": f"h{index}"}
                for index, item in enumerate(
                    payload.get("invention_hypotheses") or [], start=1
                )
                if isinstance(item, dict)
            ]
            blueprints = []
            for index, item in enumerate(
                payload.get("experiment_blueprints") or [], start=1
            ):
                if not isinstance(item, dict):
                    continue
                experiment = {
                    **item,
                    "experiment_id": f"e{index}",
                    "target_hypothesis_ids": [
                        f"h{min(index, max(1, len(hypotheses)))}"
                    ],
                    "research_question_alignment": (
                        f"This frozen comparison directly tests: {question}"
                    ),
                    "baseline": "A source-blind constant scorer on the same frozen cases.",
                    "expected_artifacts": [
                        "dataset.json",
                        "baseline metrics",
                        "candidate metrics",
                        "promotion decision",
                    ],
                }
                if str(item.get("tier") or "") == "smoke_test":
                    chunks = [
                        chunk
                        for chunk in evidence_pack.get("source_document_chunks") or []
                        if isinstance(chunk, dict)
                        and len(str(chunk.get("text") or "").strip()) >= 8
                    ]
                    evidence_ids = [
                        str(value)
                        for hypothesis in hypotheses
                        for value in hypothesis.get("evidence_ids") or []
                        if str(value).strip()
                    ]
                    evidence_id = evidence_ids[0] if evidence_ids else ""
                    anchor = (
                        str(chunks[0].get("text") or "").strip()[:96]
                        if chunks
                        else ""
                    )
                    metric_name = "artifact_reproducibility_score"
                    baseline_program = """\
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
samples = [0.0 for _case in payload["cases"]]
json.dump(
    {"artifact_reproducibility_score": {"samples": samples, "workload_ids": [case["workload_id"] for case in payload["cases"]]}},
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""
                    candidate_program = """\
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
samples = [1.0 if case.get("evidence_anchor") in case.get("source_text", "") else 0.0 for case in payload["cases"]]
json.dump(
    {"artifact_reproducibility_score": {"samples": samples, "workload_ids": [case["workload_id"] for case in payload["cases"]]}},
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""
                    experiment["domain_execution_spec"] = {
                        "status": "ready" if evidence_id and anchor else "blocked",
                        "blocker": (
                            ""
                            if evidence_id and anchor
                            else "fixture lacks a stored public source-document chunk"
                        ),
                        "hypothesis_statement": (
                            "Evidence-bound artifact verification improves reproducibility "
                            "on the fixed source-derived workload compared with a source-blind baseline."
                        ),
                        "confidence": 0.7,
                        "evidence_ids": [evidence_id] if evidence_id else [],
                        "dataset": {
                            "name": "Frozen source-bound artifact fixtures",
                            "provenance_kind": "curated",
                            "license_id": "source-scoped-research-only",
                            "split_definition": "Two fixed checks over one stored public evidence chunk",
                            "sampling_method": "Deterministic first grounded chunk",
                            "generation_provenance": "Cases retain an exact substring from stored source evidence.",
                            "cases": [
                                {
                                    "workload_id": "artifact-anchor-1",
                                    "evidence_id": evidence_id,
                                    "evidence_anchor": anchor,
                                    "annotation": {"target": 1},
                                },
                                {
                                    "workload_id": "artifact-anchor-2",
                                    "evidence_id": evidence_id,
                                    "evidence_anchor": anchor,
                                    "annotation": {"target": 1},
                                },
                            ],
                        },
                        "metric": {
                            "name": metric_name,
                            "direction": "higher_is_better",
                            "unit": "proportion",
                            "aggregation": "mean",
                            "baseline_value": 0.0,
                            "tolerance": 0.0,
                            "minimum_samples": 2,
                            "uncertainty_method": "range",
                            "confidence_level": 0.95,
                            "promotion_threshold": 0.5,
                            "role": "promotion",
                        },
                        "baseline_program": baseline_program,
                        "candidate_program": candidate_program,
                        "falsification_criteria": (
                            f"Reject when {metric_name} improvement is below 0.50."
                        ),
                    }
                blueprints.append(experiment)
            payload["invention_hypotheses"] = hypotheses
            payload["experiment_blueprints"] = blueprints
        elif agent_id == "implementation_architect_agent":
            payload["supports_experiment_ids"] = ["e1", "e2", "e3"]
        elif agent_id == "research_invention_synthesizer_agent":
            hypotheses = [
                {**item, "id": str(item.get("id") or f"h{index}")}
                for index, item in enumerate(
                    payload.get("invention_hypotheses") or [], start=1
                )
                if isinstance(item, dict)
            ]
            blueprints = [
                {
                    **item,
                    "experiment_id": str(
                        item.get("experiment_id") or f"e{index}"
                    ),
                    "target_hypothesis_ids": list(
                        item.get("target_hypothesis_ids")
                        or [f"h{min(index, max(1, len(hypotheses)))}"]
                    ),
                    "research_question_alignment": str(
                        item.get("research_question_alignment")
                        or f"This frozen comparison directly tests: {question}"
                    ),
                }
                for index, item in enumerate(
                    payload.get("experiment_blueprints") or [], start=1
                )
                if isinstance(item, dict)
            ]
            payload["invention_hypotheses"] = hypotheses
            payload["experiment_blueprints"] = blueprints
            architecture = dict(payload.get("implementation_architecture") or {})
            architecture["supports_experiment_ids"] = [
                str(item["experiment_id"]) for item in blueprints
            ]
            payload["implementation_architecture"] = architecture
            payload["coherence_review"] = {
                "status": "pass",
                "alignment_summary": (
                    "The frozen question, evidence-bound hypotheses, linked experiments, "
                    "and implementation path form one falsifiable chain."
                ),
                "unresolved_mismatches": [],
            }

        return {
            **payload,
            "_ai": {
                "status": "pass",
                "provider": "fixture",
                "model": "fixture-high",
            },
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.94,
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_expansion.run_quality_checked_ai_agent",
        accepted_fixture_research_lane,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.research_invention.run_quality_checked_ai_agent",
        accepted_fixture_research_lane,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.preflight._check_model_route",
        lambda **kwargs: {
            "status": "pass",
            "agent_id": str(kwargs["requirement"]["agent_id"]),
            "provider": str(kwargs["requirement"].get("provider") or "fixture"),
            "model": "fixture-high",
            "reasoning_tier": "xhigh",
            "health": "available",
            "capability_route": str(
                kwargs["requirement"].get("capability_route") or "basic_json"
            ),
            "half_open_probe": {"status": "not_needed"},
        },
    )
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "artifacts/personal-feeds").mkdir(parents=True)
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/output-products.yaml").write_text(
        (Path.cwd() / "config/output-products.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (project / "config/source-universe.yaml").write_text(
        (Path.cwd() / "config/source-universe.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (project / "config/research-agents.yaml").write_text(
        (Path.cwd() / "config/research-agents.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (project / "config/source-universe-v2.yaml").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "canonical_sources": [
                    {
                        "id": "src_openai_research",
                        "display_name": "OpenAI Research",
                        "source_type": "official_blog",
                        "canonical_url": "https://openai.com/research/test",
                        "identity_evidence": [
                            {
                                "id": "identity_openai_research_fixture",
                                "evidence_type": "canonical_owner_page",
                                "source_url": "https://openai.com/",
                                "claim": "The fixture uses the canonical OpenAI domain.",
                                "confidence": 0.99,
                                "verified": True,
                                "independent": True,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    for policy_name in (
        "source-quality-policy.yaml",
        "capture-policy.yaml",
        "profile-policy.yaml",
    ):
        (project / "config" / policy_name).write_text(
            (Path.cwd() / "config" / policy_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (project / "config/market-symbols.yaml").write_text(
        json.dumps(
            {
                "groups": [
                    {
                        "id": "ai_equities",
                        "topic_ids": ["topic_ai_capital"],
                        "symbols": [{"symbol": "NVDA", "label": "NVIDIA", "priority": "p0"}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "config/people-registry.yaml").write_text(
        json.dumps(
            {
                "people": [
                    {
                        "id": "person_simon_willison",
                        "display_name": "Simon Willison",
                        "handles": {"x": "simonw"},
                        "priority": "p0",
                        "status": "probation",
                        "trust_score": 9,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "config/sources-registry.yaml").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_openai_research",
                        "name": "OpenAI Research",
                        "type": "research_page",
                        "platform": "web",
                        "url": "https://openai.com/research/test",
                        "status": "probation",
                        "tier": 1,
                        "collector": "official_blog",
                    },
                    {
                        "id": "src_cloudflare_developers",
                        "name": "Cloudflare Developers",
                        "type": "developer_platform",
                        "platform": "cloudflare",
                        "url": "https://developers.cloudflare.com/",
                        "status": "candidate",
                        "tier": 2,
                        "collector": "docs_changelog_events",
                    },
                    {
                        "id": "src_arxiv_cs_ai",
                        "name": "arXiv cs.AI",
                        "type": "paper_index",
                        "platform": "arxiv",
                        "status": "probation",
                        "tier": 1,
                        "collector": "paper_sources",
                        "query": "cat:cs.AI",
                        "max_results": 2,
                    },
                    {
                        "id": "src_x_simonw",
                        "name": "Simon Willison X",
                        "type": "personal_x",
                        "platform": "x",
                        "parent_person_id": "person_simon_willison",
                        "handle": "simonw",
                        "status": "probation",
                        "tier": 1,
                        "collector": "x_sources",
                    },
                    {
                        "id": "src_zhihu_collection_747285069",
                        "name": "Zhihu Collection",
                        "type": "personal_collection",
                        "platform": "zhihu",
                        "status": "probation",
                        "tier": 2,
                        "collector": "logged_in_browser_snapshot",
                    },
                    {
                        "id": "src_market_yahoo",
                        "name": "Market",
                        "type": "market_data",
                        "platform": "yahoo_finance",
                        "status": "probation",
                        "tier": 1,
                        "collector": "market_data",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "config/deep-research-official-plan.yaml").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "openai_research_test",
                        "source_id": "src_openai_research",
                        "url": "https://openai.com/research/test",
                        "section": "research_labs",
                        "type": "analysis_card",
                        "topic_ids": ["topic_agent_runtime"],
                        "org_ids": [],
                        "history_urls": ["https://openai.com/research/history"],
                        "priority": "critical",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "contracts/daily-heavy-intelligence.yaml").write_text(
        (Path.cwd() / "contracts/daily-heavy-intelligence.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    def fake_collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, object]:
        image_path = asset_dir / f"{stem}.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(b"png")
        return {
            "url": url,
            "title": "Official agent runtime research",
            "summary": "Official release about agent runtime and visible artifacts.",
            "excerpt": "Official release about agent runtime and visible artifacts.",
            "published_at": "2026-06-04T00:00:00Z",
            "image_path": str(image_path),
            "html_path": str(html_dir / f"{stem}.html"),
            "fetch_method": "fixture_page",
        }

    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2606.00001v1</id>
        <updated>2026-06-03T10:00:00Z</updated>
        <published>2026-06-03T10:00:00Z</published>
        <title>Agent workflow benchmark with code and dataset</title>
        <summary>Research benchmark for agent workflow evaluation with dataset and code release.</summary>
        <author><name>Simon Willison</name></author>
        <link href="http://arxiv.org/abs/2606.00001v1" rel="alternate" type="text/html"/>
        <link title="pdf" href="http://arxiv.org/pdf/2606.00001v1" rel="related" type="application/pdf"/>
      </entry>
    </feed>
    """
    rss = """
    <rss><channel><item>
      <title>Agents and workflow artifacts with @simonw</title>
      <link>https://x.com/simonw/status/123</link>
      <description>Agent runtime commentary with visible artifacts.</description>
      <pubDate>Wed, 04 Jun 2026 10:00:00 GMT</pubDate>
    </item></channel></rss>
    """

    monkeypatch.setattr("getinfo.collectors.official_sources.collect_page", fake_collect_page)
    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)
    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", lambda url: ET.fromstring(atom))
    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_xml", lambda url: ET.fromstring(rss))
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            provider: (
                lambda query, *, max_results=5: [
                    {
                        "provider": "fixture_provider",
                        "title": f"Fixture deep research evidence for {query}",
                        "url": f"https://example.com/deep-research/{abs(hash(query)) % 100000}",
                        "summary": "Fixture evidence with paper, code, lab, benchmark, and implementation context.",
                        "source_type": "paper_index",
                        "raw": {"query": query},
                        "published_at": "2026-06-04",
                        "score_hint": 0.76,
                    }
                ]
            )
            for provider in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")
        },
    )
    monkeypatch.setattr(
        "getinfo.collectors.market_data._fetch_quote",
        lambda symbol: {
            "symbol": symbol,
            "price": 100.0,
            "change_percent": 1.25,
            "currency": "USD",
            "market_time": "2026-06-04",
            "source": "fixture",
            "raw": {},
        },
    )

    init_sqlite(project / "artifacts/personal-feeds/personal-feeds.sqlite")
    with sqlite3.connect(project / "artifacts/personal-feeds/personal-feeds.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_private', 'src_zhihu_collection_747285069',
                    'https://www.zhihu.com/question/1/answer/2', 'Private AI note',
                    '2026-06-04T00:00:00Z', '{"collector":"fixture"}', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_private', 'raw_private', 'https://www.zhihu.com/question/1/answer/2',
                    'private-ai-note',
                    '{"title":"Private AI note","summary":"Private note about AI systems","privacy_level":"private_personalized","topic_ids":["topic_learning_path"],"text_length":1600}')
            """
        )
        conn.execute(
            """
            INSERT INTO personal_feed_items
              (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at,
               item_status, judgment, privacy_level, publishable, raw_json)
            VALUES ('pfi_private', 'snap', 'src_zhihu_collection_747285069',
                    'https://www.zhihu.com/question/1/answer/2', 'Private AI note',
                    'Author', 'Private note about AI systems', '2026-06-04T00:00:00Z',
                    'valuable', '{"value_score":44}', 'private_personalized', 0, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO personal_feed_item_details
              (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
               normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
               text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
            VALUES ('pfi_private', 'fetched', 'fixture', 'https://www.zhihu.com/question/1/answer/2',
                    'raw_private', 'norm_private', NULL, NULL, NULL, 1600, 0, 0,
                    '2026-06-04T00:00:00Z', NULL, '{}')
            """
        )
        conn.commit()

    result = run_contract(
        project / "contracts/daily-heavy-intelligence.yaml",
        project_root=project,
        dry_run=False,
        run_id="daily_heavy_test",
    )
    artifact_dir = Path(result["artifact_dir"])
    with sqlite3.connect(artifact_dir / "run.sqlite") as conn:
        signal_count = conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0]
        topic_count = conn.execute("SELECT COUNT(*) FROM research_topics").fetchone()[0]
        timeline_count = conn.execute("SELECT COUNT(*) FROM topic_timeline").fetchone()[0]
        round_count = conn.execute("SELECT COUNT(*) FROM analysis_rounds").fetchone()[0]
        artifact_count = conn.execute("SELECT COUNT(*) FROM analysis_artifacts").fetchone()[0]
        report_count = conn.execute("SELECT COUNT(*) FROM report_outputs").fetchone()[0]
        media_count = conn.execute("SELECT COUNT(*) FROM media_assets WHERE media_type = 'evidence_asset'").fetchone()[0]

    assert result["status"] == "passed", result
    assert signal_count >= 1
    assert topic_count >= 1
    assert timeline_count >= 1
    assert round_count >= 9
    assert artifact_count >= 1
    assert report_count == 6
    assert media_count >= 1
    report_dir = artifact_dir.parents[2] / "reports" / artifact_dir.parent.name
    assert "## Flash Layer" in (report_dir / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "## Deep Intelligence Layer" in (report_dir / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
