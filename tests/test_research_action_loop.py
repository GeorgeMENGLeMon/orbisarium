from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.research_action_loop import (
    _resolve_cycle_id,
    compile_research_action_candidates,
    research_action_context_for_topic,
    run_research_action_loop,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now
from getinfo.webui.server import research_institute_summary


def _conn(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "research-actions.sqlite"
    init_sqlite(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def test_research_action_loop_uses_run_id_when_no_institute_cycle_exists(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        assert _resolve_cycle_id(conn, run_id="golden_action_run") == "golden_action_run"


def _seed_topic(conn: sqlite3.Connection) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_autoresearch', 'Karpathy AutoResearch as a reusable research loop',
                'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES ('raw_autoresearch', 'src_karpathy_blog',
                'https://example.com/autoresearch', 'AutoResearch source', ?,
                '{"official": true}', '{}')
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES ('event_autoresearch', 'raw_autoresearch',
                'https://example.com/autoresearch', 'autoresearch-fixture', ?)
        """,
        (
            json.dumps(
                {
                    "title": "AutoResearch source",
                    "summary": "A bounded loop changes one research variable, evaluates it, and keeps only measured improvements.",
                },
                ensure_ascii=False,
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES ('te_autoresearch', 'topic_autoresearch', 'normalized_event',
                'event_autoresearch', 'src_karpathy_blog',
                'https://example.com/autoresearch', 94, 'fact', 'public', ?, '{}')
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, raw_json, created_at, updated_at)
        VALUES ('doc_autoresearch', 'event_autoresearch', 'raw_autoresearch',
                'https://example.com/autoresearch', 'AutoResearch source', 'personal_blog',
                'public', 'private_review_required', 'fixture', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_autoresearch', 'doc_autoresearch', 0, '[]',
                'AutoResearch repeatedly proposes one bounded change, runs an objective evaluation, and keeps or reverts the candidate from measured evidence.',
                139, 'hash-autoresearch', '{}', ?)
        """,
        (now,),
    )
    idea = {
        "topic_id": "topic_autoresearch",
        "topic_title": "Karpathy AutoResearch as a reusable research loop",
        "evidence_ids": ["event_autoresearch"],
        "paper_lineage": {
            "prior_work": ["automated experimentation", "scientific discovery agents"],
            "missing_links": ["measured comparisons with evaluator-optimizer loops"],
        },
        "people_graph_notes": {
            "people": ["Andrej Karpathy"],
            "labs": ["independent open research"],
            "missing_edges": ["method adoption by coding-agent teams"],
        },
        "method_transfer_candidates": [
            {
                "method": "one-variable measured keep/revert loop",
                "target_domain": "GetInformation collector and report optimization",
                "test": "Lock a baseline metric, mutate one component, then keep or revert.",
            }
        ],
        "implementation_architecture": {
            "build_path": ["lock baseline", "create candidate workspace", "evaluate", "keep or revert"],
            "components": ["mutation planner", "runner", "metric ledger", "decision gate"],
            "interfaces": ["candidate manifest", "metric observation", "decision receipt"],
        },
        "experiment_blueprints": [
            {
                "tier": "smoke_test",
                "experiment_type": "autoresearch_method_transfer",
                "title": "Compare one-variable collector mutations",
                "dataset": "saved collector fixtures",
                "code_plan": "Run baseline and one parser mutation in isolated workspaces.",
                "compute_estimate": "CPU only, under five minutes",
                "evaluation_metric": "document completeness and parser failure rate",
                "falsification_criteria": "Reject when quality does not improve or a guardrail regresses.",
            }
        ],
        "personal_research_fit": {
            "study_path": ["understand baseline locking", "implement one bounded mutation", "read metric receipts"],
            "project_seed": "Apply AutoResearch to one GetInformation collector.",
        },
        "forecast_watchpoints": [
            {
                "statement": "Measured agent loops will replace prompt-only optimization for bounded engineering tasks.",
                "horizon": "90 days",
                "triggers": ["independent replications", "reliable keep/revert metrics"],
                "falsifiers": ["no gain over evaluator-only baselines"],
            }
        ],
        "method_patterns": [
            {
                "name": "bounded measured keep/revert loop",
                "pattern_type": "autoresearch",
                "reusable_in": ["collector", "renderer", "research invention"],
            }
        ],
        "next_exploration_tasks": [
            {
                "task_type": "autoresearch_method_backfill",
                "query": "AutoResearch measured keep revert loop related systems papers replications",
                "rationale": "Find independent implementations, limitations, and adjacent methods.",
            }
        ],
        "next_build_tasks": [
            {
                "task_type": "prototype_autoresearch_adapter",
                "title": "Prototype an AutoResearch adapter for collector mutations",
            }
        ],
    }
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
           idea_json, created_at, updated_at)
        VALUES ('idea_autoresearch', 'topic_autoresearch', 'seed_run',
                'Transfer AutoResearch into GetInformation', 'candidate', 0.91,
                '["event_autoresearch"]', ?, ?, ?)
        """,
        (json.dumps(idea, ensure_ascii=False), now, now),
    )
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES ('bp_autoresearch', 'topic_autoresearch', 'idea_autoresearch',
                'smoke_test', 'autoresearch_method_transfer',
                'Compare one-variable collector mutations', 'candidate',
                'saved collector fixtures',
                'Run baseline and one parser mutation in isolated workspaces.',
                'CPU only, under five minutes',
                'document completeness and parser failure rate',
                'Reject when quality does not improve or a guardrail regresses.',
                ?, ?, ?)
        """,
        (json.dumps(idea["experiment_blueprints"][0], ensure_ascii=False), now, now),
    )
    conn.commit()


def _planner(**kwargs: Any) -> dict[str, Any]:
    candidates = kwargs["candidates"]
    return {
        "portfolio_thesis": "Use AutoResearch as a measured decision loop, then test where the method transfers and where it breaks.",
        "selected_candidate_ids": [item["candidate_id"] for item in candidates],
        "priority_overrides": {},
        "additional_actions": [],
        "stop_conditions": ["all selected actions have validated artifacts or explicit blockers"],
        "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
    }


def _worker(**kwargs: Any) -> dict[str, Any]:
    action = kwargs["action"]
    artifact_type = action["expected_artifact_types"][0]
    evidence_ids = action["evidence_ids"]
    return {
        "action_id": action["id"],
        "execution_summary": (
            f"Executed {action['action_kind']} as a bounded research operation. "
            "The result preserves the original evidence, states the transferable mechanism, "
            "defines a falsifiable next step, and records what would stop the loop."
        ),
        "outputs": [
            {
                "artifact_type": artifact_type,
                "title": f"Validated {action['action_kind']} output",
                "content": {
                    "mechanism": "Change one variable while holding the baseline, evaluator, and promotion criterion fixed.",
                    "implementation": ["lock baseline", "run candidate", "compare metric", "keep or revert"],
                    "future_trajectory": "If repeated across domains, the method becomes a reusable research operating primitive.",
                },
                "evidence_ids": evidence_ids,
                "confidence": 0.84,
            }
        ],
        "new_questions": ["Which evaluation metric is hardest for an agent to game?"],
        "next_actions": [],
        "uncertainties": ["Transfer quality depends on an objective and stable metric."],
        "stop_or_continue": "stop",
        "evidence_ids": evidence_ids,
        "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
    }


def test_compiler_turns_one_idea_into_a_broad_research_action_portfolio(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        candidates = compile_research_action_candidates(conn, topic_id="topic_autoresearch")

    kinds = {item["action_kind"] for item in candidates}
    assert {
        "investigate_evidence",
        "trace_paper_lineage",
        "expand_people_graph",
        "transfer_method",
        "build_prototype",
        "run_experiment",
        "build_learning_module",
        "monitor_forecast",
        "adopt_system_method",
    } <= kinds
    assert all(item["evidence_ids"] == ["event_autoresearch"] for item in candidates)
    assert all(item["success_criteria"] for item in candidates)
    assert all(item["expected_artifact_types"] for item in candidates)


def test_do_agent_executes_research_actions_and_materializes_real_side_effects(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_test",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=20,
            max_rounds=2,
            planner=_planner,
            worker=_worker,
        )
        action_rows = conn.execute(
            "SELECT action_type, status, action_json FROM research_action_items ORDER BY action_type"
        ).fetchall()
        artifact_rows = conn.execute(
            "SELECT artifact_type, uri, raw_json FROM artifacts WHERE artifact_type LIKE 'research_action_%'"
        ).fetchall()
        autoresearch_rows = conn.execute(
            "SELECT domain, status, mutation_type, task_json FROM recommended_autoresearch_tasks"
        ).fetchall()
        blueprint = conn.execute(
            "SELECT status, blueprint_json FROM experiment_blueprints WHERE id='bp_autoresearch'"
        ).fetchone()

    assert result["status"] == "pass"
    assert result["planned_action_count"] >= 9
    assert result["completed_action_count"] >= 7
    assert result["delegated_action_count"] >= 2
    assert result["blocked_action_count"] == 0
    assert result["new_artifact_count"] >= 7
    assert {row["status"] for row in action_rows} <= {"completed_validated", "delegated"}
    assert all(Path(row["uri"]).exists() for row in artifact_rows)
    assert any(row["artifact_type"] == "research_action_loop_json" for row in artifact_rows)
    assert any(row["artifact_type"] == "research_action_method_adoption_blueprint" for row in artifact_rows)
    assert any(row["mutation_type"] == "research_method_adoption" for row in autoresearch_rows)
    assert blueprint is not None
    assert blueprint["status"] == "queued"
    assert (tmp_path / "research-action-loop.json").exists()
    assert (tmp_path / "research-action-loop.jsonl").exists()


def test_do_agent_does_not_fake_completion_when_planner_is_unavailable(tmp_path: Path) -> None:
    def unavailable_planner(**kwargs: Any) -> dict[str, Any]:
        return {
            "portfolio_thesis": "fallback",
            "selected_candidate_ids": [item["candidate_id"] for item in kwargs["candidates"]],
            "additional_actions": [],
            "stop_conditions": [],
            "_ai": {"status": "skipped_missing_credentials", "fallback_used": True},
            "_quality": {"status": "fail", "blockers": ["semantic_critic_unavailable"]},
        }

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_blocked",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=unavailable_planner,
            worker=_worker,
        )
        statuses = {
            row["status"]
            for row in conn.execute("SELECT status FROM research_action_items").fetchall()
        }

    assert result["status"] == "blocked_model_unavailable"
    assert result["completed_action_count"] == 0
    assert statuses == {"blocked_model_unavailable"}


def test_worker_discovery_is_validated_then_executed_as_a_second_round(tmp_path: Path) -> None:
    proposed = False

    def recursive_worker(**kwargs: Any) -> dict[str, Any]:
        nonlocal proposed
        payload = _worker(**kwargs)
        action = kwargs["action"]
        if action["action_kind"] == "transfer_method" and not proposed:
            proposed = True
            payload["stop_or_continue"] = "continue"
            payload["next_actions"] = [
                {
                    "action_kind": "investigate_evidence",
                    "objective": "Find an independent replication that could falsify the transfer claim.",
                    "evidence_ids": ["event_autoresearch"],
                    "success_criteria": [
                        "Record at least one independent implementation or an explicit evidence gap."
                    ],
                    "expected_artifact_types": ["evidence_investigation_brief"],
                    "execution_mode": "delegate_exploration",
                    "risk_level": "low",
                    "parameters": {
                        "query": "AutoResearch independent replication limitations",
                    },
                }
            ]
        return payload

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_recursive",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=20,
            max_rounds=2,
            planner=_planner,
            worker=recursive_worker,
        )
        recursive_rows = conn.execute(
            """
            SELECT status, action_json
            FROM research_action_items
            WHERE action_type='investigate_evidence'
              AND action_json LIKE '%independent replication%'
            """
        ).fetchall()
        exploration_rows = conn.execute(
            """
            SELECT status, query, task_json
            FROM exploration_tasks
            WHERE query='AutoResearch independent replication limitations'
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert result["round_count"] == 2
    assert result["recursive_action_count"] == 1
    assert result["rejected_recursive_action_count"] == 0
    assert len(recursive_rows) == 1
    assert recursive_rows[0]["status"] == "delegated"
    assert len(exploration_rows) == 1
    assert exploration_rows[0]["status"] == "queued"


def test_research_action_agents_are_explicitly_routed() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    agents = config["agents"]
    workers = config["worker_registry"]

    assert agents["research_do_orchestrator_agent"]["model"] == "gpt-5.6-sol"
    assert agents["research_do_orchestrator_agent"]["timeout"] >= 300
    assert agents["research_do_source_worker"]["model"] == "gpt-5.6-sol"
    assert agents["research_do_source_worker"]["reasoning_effort"] == "high"
    assert agents["research_do_invention_worker"]["model"] == "gpt-5.6-sol"
    assert agents["mid_extraction_worker"]["model"] == "gpt-5.6-sol"
    assert workers["research_do_source_worker"]["allowed_tools"] == ["read", "search"]
    assert "graph" in workers["research_do_graph_worker"]["allowed_tools"]


def test_planner_and_workers_receive_the_same_original_text_context(tmp_path: Path) -> None:
    observed: dict[str, Any] = {}

    def context_planner(**kwargs: Any) -> dict[str, Any]:
        observed["planner_context"] = kwargs["context"]
        return _planner(**kwargs)

    def context_worker(**kwargs: Any) -> dict[str, Any]:
        observed.setdefault("worker_contexts", []).append(kwargs["context"])
        return _worker(**kwargs)

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_context",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=context_planner,
            worker=context_worker,
        )

    assert result["status"] == "pass"
    planner_context = observed["planner_context"]
    assert planner_context["context_id"].startswith("research_action_context_")
    assert planner_context["document_chunks"][0]["id"] == "chunk_autoresearch"
    assert "repeatedly proposes one bounded change" in planner_context["document_chunks"][0]["text"]
    assert planner_context["research_idea"]["method_patterns"][0]["pattern_type"] == "autoresearch"
    assert observed["worker_contexts"]
    assert all(item["context_id"] == planner_context["context_id"] for item in observed["worker_contexts"])


def test_unfinished_recursive_action_is_persisted_and_resumed_next_cycle(tmp_path: Path) -> None:
    proposed = False

    def one_child_worker(**kwargs: Any) -> dict[str, Any]:
        nonlocal proposed
        payload = _worker(**kwargs)
        if kwargs["action"]["action_kind"] == "transfer_method" and not proposed:
            proposed = True
            payload["stop_or_continue"] = "continue"
            payload["next_actions"] = [
                {
                    "action_kind": "investigate_evidence",
                    "objective": "Verify whether the measured loop survives a different evaluator.",
                    "evidence_ids": ["event_autoresearch"],
                    "success_criteria": ["Find an independent evaluator comparison or record the gap."],
                    "expected_artifact_types": ["evidence_investigation_brief"],
                    "execution_mode": "delegate_exploration",
                    "parameters": {"query": "AutoResearch evaluator sensitivity comparison"},
                }
            ]
        return payload

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        first = run_research_action_loop(
            conn,
            run_id="do_agent_defer_first",
            artifact_dir=tmp_path / "first",
            topic_limit=1,
            max_rounds=1,
            planner=_planner,
            worker=one_child_worker,
        )
        deferred = conn.execute(
            "SELECT status, action_json FROM research_action_items WHERE status='queued_next_cycle'"
        ).fetchall()
        second = run_research_action_loop(
            conn,
            run_id="do_agent_defer_second",
            artifact_dir=tmp_path / "second",
            topic_limit=1,
            max_rounds=1,
            planner=_planner,
            worker=_worker,
        )
        resumed_task = conn.execute(
            "SELECT status FROM exploration_tasks WHERE query='AutoResearch evaluator sensitivity comparison'"
        ).fetchone()

    assert first["deferred_action_count"] == 1
    assert len(deferred) == 1
    assert second["resumed_action_count"] == 1
    assert resumed_task is not None
    assert resumed_task["status"] == "queued"


def test_recursive_action_over_action_budget_is_queued_instead_of_dropped(tmp_path: Path) -> None:
    proposed = False

    def budget_worker(**kwargs: Any) -> dict[str, Any]:
        nonlocal proposed
        payload = _worker(**kwargs)
        if kwargs["action"]["action_kind"] == "transfer_method" and not proposed:
            proposed = True
            payload["stop_or_continue"] = "continue"
            payload["next_actions"] = [
                {
                    "action_kind": "trace_paper_lineage",
                    "objective": "Trace the evaluator lineage before adopting the method.",
                    "evidence_ids": ["event_autoresearch"],
                    "success_criteria": ["Record prior evaluator designs and one unresolved comparison."],
                    "expected_artifact_types": ["paper_lineage_map"],
                }
            ]
        return payload

    def one_action_planner(**kwargs: Any) -> dict[str, Any]:
        candidate = next(
            item for item in kwargs["candidates"] if item["action_kind"] == "transfer_method"
        )
        return {
            "selected_candidate_ids": [candidate["candidate_id"]],
            "additional_actions": [],
            "portfolio_thesis": "Test action budget persistence.",
            "stop_conditions": [],
            "priority_overrides": {},
            "_ai": {"status": "pass", "used_fallback": False},
            "_quality": {"status": "pass", "semantic_score": 0.9},
        }

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_budget",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=1,
            max_rounds=3,
            planner=one_action_planner,
            worker=budget_worker,
        )
        deferred = conn.execute(
            """
            SELECT status, action_json
            FROM research_action_items
            WHERE status='queued_next_cycle'
            """
        ).fetchall()

    assert result["deferred_action_count"] == 1
    assert len(deferred) == 1
    deferred_action = json.loads(deferred[0]["action_json"])
    assert deferred_action["action_kind"] == "trace_paper_lineage"
    assert deferred_action["objective"] == "Trace the evaluator lineage before adopting the method."


def test_do_agent_reuses_the_current_institute_cycle_for_dashboard_visibility(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        conn.execute(
            """
            INSERT INTO research_institute_cycles
              (id, run_id, cycle_type, status, selected_topics_json, portfolio_json,
               action_summary_json, artifact_path, created_at, updated_at)
            VALUES ('cycle_visible', 'shared_run', 'private_research_institute_loop',
                    'pass', '[]', '[]', '{}', NULL, 'now', 'now')
            """
        )
        conn.commit()
        result = run_research_action_loop(
            conn,
            run_id="shared_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=_planner,
            worker=_worker,
        )
        cycle_ids = {
            row["cycle_id"]
            for row in conn.execute("SELECT DISTINCT cycle_id FROM research_action_items").fetchall()
        }

    assert result["cycle_id"] == "cycle_visible"
    assert cycle_ids == {"cycle_visible"}


def test_dashboard_exposes_do_agent_objective_and_materialized_artifacts(tmp_path: Path) -> None:
    db_path = tmp_path / "research-actions.sqlite"
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        conn.execute(
            """
            INSERT INTO research_institute_cycles
              (id, run_id, cycle_type, status, selected_topics_json, portfolio_json,
               action_summary_json, artifact_path, created_at, updated_at)
            VALUES ('cycle_dashboard', 'dashboard_run', 'private_research_institute_loop',
                    'pass', '[]', '[]', '{}', NULL, 'now', 'now')
            """
        )
        conn.commit()
        run_research_action_loop(
            conn,
            run_id="dashboard_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=_planner,
            worker=_worker,
        )
        action_context = research_action_context_for_topic(conn, topic_id="topic_autoresearch")

    summary = research_institute_summary(db_path, limit=20)
    completed = next(item for item in summary["actions"] if item["status"] == "completed_validated")

    assert completed["title"] != completed["actionType"]
    assert "objective" in completed
    assert completed["artifactPaths"]
    assert all(Path(path).exists() for path in completed["artifactPaths"])
    assert summary["doAgent"]["completed_action_count"] >= 7
    assert action_context["completed_actions"]
    assert action_context["delegated_actions"]
    assert all(
        Path(path).exists()
        for action in action_context["completed_actions"]
        for path in action["artifact_paths"]
    )
