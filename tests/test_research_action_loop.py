from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.research_action_loop import (
    _default_planner,
    _default_worker,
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


def test_compiler_preserves_text_method_patterns_as_adoption_candidates(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        row = conn.execute(
            "SELECT idea_json FROM research_ideas WHERE id='idea_autoresearch'"
        ).fetchone()
        payload = json.loads(row[0])
        payload["method_patterns"] = [
            "Paired forced-restart evaluation with matched no-interruption runs."
        ]
        conn.execute(
            "UPDATE research_ideas SET idea_json=? WHERE id='idea_autoresearch'",
            (json.dumps(payload, ensure_ascii=False),),
        )

        candidates = compile_research_action_candidates(
            conn,
            topic_id="topic_autoresearch",
        )

    adoption = [
        item for item in candidates if item["action_kind"] == "adopt_system_method"
    ]
    assert len(adoption) == 1
    assert adoption[0]["parameters"]["method_pattern"] == {
        "name": "Paired forced-restart evaluation with matched no-interruption runs.",
        "description": "Paired forced-restart evaluation with matched no-interruption runs.",
        "pattern_type": "research_method_loop",
    }


def test_orchestrator_accepts_audited_priority_override_objects(tmp_path: Path) -> None:
    overridden_candidate_id = ""

    def planner_with_audit(**kwargs: Any) -> dict[str, Any]:
        nonlocal overridden_candidate_id
        payload = _planner(**kwargs)
        overridden_candidate_id = kwargs["candidates"][0]["candidate_id"]
        payload["priority_overrides"] = {
            overridden_candidate_id: {
                "from": kwargs["candidates"][0]["priority"],
                "to": "p0",
                "reason": "This action is the prerequisite for the bounded portfolio.",
            }
        }
        return payload

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_priority_override_object",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=20,
            planner=planner_with_audit,
            worker=_worker,
        )
        rows = conn.execute(
            "SELECT priority, action_json FROM research_action_items"
        ).fetchall()

    assert result["status"] == "pass"
    assert any(
        json.loads(row["action_json"])["candidate_id"] == overridden_candidate_id
        and row["priority"] == "p0"
        and json.loads(row["action_json"])["priority_override"]["reason"]
        == "This action is the prerequisite for the bounded portfolio."
        for row in rows
    )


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


def test_worker_may_cite_original_chunks_registered_in_its_shared_context(tmp_path: Path) -> None:
    def one_learning_action(**kwargs: Any) -> dict[str, Any]:
        candidate = next(
            item for item in kwargs["candidates"] if item["action_kind"] == "build_learning_module"
        )
        return {
            "portfolio_thesis": "Build a source-grounded learning object.",
            "selected_candidate_ids": [candidate["candidate_id"]],
            "priority_overrides": {},
            "additional_actions": [],
            "stop_conditions": ["the learning object cites only allocated evidence"],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
        }

    def chunk_citing_worker(**kwargs: Any) -> dict[str, Any]:
        action = kwargs["action"]
        return {
            "action_id": action["id"],
            "execution_summary": "Built a learning module from the allocated original source chunk.",
            "outputs": [
                {
                    "artifact_type": "learning_module",
                    "title": "Source-grounded AutoResearch module",
                    "content": {
                        "lesson": "Change one bounded variable and keep or revert from measured evidence.",
                        "exercise": "Lock a baseline before changing the collector.",
                    },
                    "evidence_ids": ["event_autoresearch", "chunk_autoresearch"],
                    "confidence": 0.9,
                }
            ],
            "new_questions": ["Which metric is hardest to game?"],
            "next_actions": [],
            "uncertainties": ["Transfer remains untested outside the fixture."],
            "stop_or_continue": "stop",
            "evidence_ids": ["event_autoresearch", "chunk_autoresearch"],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
        }

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_context_evidence_scope",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=1,
            planner=one_learning_action,
            worker=chunk_citing_worker,
        )
        row = conn.execute(
            "SELECT status, action_json FROM research_action_items WHERE action_type='build_learning_module'"
        ).fetchone()

    assert result["completed_action_count"] == 1
    assert result["blocked_action_count"] == 0
    assert row["status"] == "completed_validated"
    artifact_path = Path(json.loads(row["action_json"])["outcome"]["artifact_paths"][0])
    assert json.loads(artifact_path.read_text(encoding="utf-8"))["evidence_ids"] == [
        "event_autoresearch",
        "chunk_autoresearch",
    ]


def test_worker_cannot_cite_an_id_outside_its_shared_context(tmp_path: Path) -> None:
    def one_learning_action(**kwargs: Any) -> dict[str, Any]:
        candidate = next(
            item for item in kwargs["candidates"] if item["action_kind"] == "build_learning_module"
        )
        return {
            "portfolio_thesis": "Build a source-grounded learning object.",
            "selected_candidate_ids": [candidate["candidate_id"]],
            "priority_overrides": {},
            "additional_actions": [],
            "stop_conditions": ["the learning object cites only allocated evidence"],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
        }

    def out_of_scope_worker(**kwargs: Any) -> dict[str, Any]:
        action = kwargs["action"]
        return {
            "action_id": action["id"],
            "execution_summary": "Attempted to cite an unallocated record.",
            "outputs": [
                {
                    "artifact_type": "learning_module",
                    "title": "Unscoped module",
                    "content": {
                        "lesson": "This content is long enough to reach the structural gate.",
                        "exercise": "The unknown citation must still make the output fail closed.",
                    },
                    "evidence_ids": ["event_autoresearch", "chunk_not_allocated"],
                    "confidence": 0.9,
                }
            ],
            "new_questions": [],
            "next_actions": [],
            "uncertainties": ["The cited chunk is outside the controlled context."],
            "stop_or_continue": "stop",
            "evidence_ids": ["event_autoresearch", "chunk_not_allocated"],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
        }

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        result = run_research_action_loop(
            conn,
            run_id="do_agent_context_evidence_rejection",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=1,
            planner=one_learning_action,
            worker=out_of_scope_worker,
        )
        row = conn.execute(
            "SELECT status, action_json FROM research_action_items WHERE action_type='build_learning_module'"
        ).fetchone()

    assert result["completed_action_count"] == 0
    assert result["blocked_action_count"] == 1
    assert row["status"] == "blocked_quality_gate"
    assert "worker_evidence_scope_violation" in json.loads(row["action_json"])["outcome"]["blockers"]


def test_default_planner_promotes_nested_research_context_into_auditable_shared_context(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "portfolio_thesis": "bounded portfolio",
            "selected_candidate_ids": ["candidate_1"],
            "priority_overrides": {},
            "additional_actions": [],
            "stop_conditions": ["review the emitted object"],
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_action_loop.run_quality_checked_ai_agent",
        fake_quality_agent,
    )
    context = {
        "evidence": [
            {
                "id": "norm_signal",
                "evidence_type": "normalized_event",
                "source_url": "https://example.com/signal",
                "title": "Signal",
                "layer": "fact",
                "privacy_level": "public",
            }
        ],
        "document_chunks": [
            {
                "id": "chunk_signal",
                "document_id": "doc_signal",
                "text": "Claim-bearing original text.",
                "title": "Signal source",
                "source_url": "https://example.com/signal",
                "source_type": "official",
                "privacy_scope": "public",
            }
        ],
        "research_idea": {"id": "idea_signal", "title": "Signal idea"},
        "hypotheses": [
            {
                "id": "hypothesis_signal",
                "title": "A falsifiable hypothesis",
                "layer": "inference",
                "confidence": 0.6,
            }
        ],
        "method_patterns": [
            {
                "id": "pattern_signal",
                "name": "Verifier loop",
                "pattern_type": "autoresearch",
            }
        ],
    }

    _default_planner(
        topic={"id": "topic_signal", "title": "Signal"},
        candidates=[
            {
                "candidate_id": "candidate_1",
                "action_kind": "investigate_evidence",
                "objective": "Investigate the signal.",
                "evidence_ids": ["norm_signal"],
                "priority": "p0",
                "risk_level": "low",
                "execution_mode": "delegated",
                "worker_agent_id": "research_do_source_worker",
                "success_criteria": ["emit evidence ledger"],
                "expected_artifact_types": ["evidence_ledger"],
                "target_ref_type": "topic",
                "target_ref_id": "topic_signal",
            }
        ],
        context=context,
        run_id="planner_context_promotion",
        artifact_dir=tmp_path,
        ai_mode="dynamic",
    )

    pack = captured["evidence_pack"]
    assert pack["document_chunks"][0]["id"] == "chunk_signal"
    assert pack["source_documents"][0]["id"] == "doc_signal"
    assert pack["prior_analysis"]["hypotheses"][0]["id"] == "hypothesis_signal"
    registry = {
        item["id"]: item
        for item in pack["verification_context"]["evidence_registry"]
    }
    assert registry["chunk_signal"]["evidence_type"] == "document_chunk"
    assert registry["hypothesis_signal"]["layer"] == "inference"
    assert registry["pattern_signal"]["evidence_type"] == "method_pattern"
    contract = captured["output_contract"]
    assert set(contract["_allow_empty_fields"]) == {
        "priority_overrides",
        "additional_actions",
    }
    assert contract["priority_overrides"]["type"] == "object"
    assert contract["priority_overrides"]["additionalProperties"]
    assert contract["additional_actions"]["type"] == "array"
    assert contract["additional_actions"]["items"]["type"] == "object"
    assert set(contract["additional_actions"]["items"]["required"]) == {
        "action_kind",
        "objective",
        "evidence_ids",
    }


def test_default_worker_promotes_nested_research_context_into_auditable_shared_context(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "action_id": "action_signal",
            "execution_summary": "Produced an evidence-bound research object.",
            "outputs": [
                {
                    "artifact_type": "evidence_investigation_brief",
                    "title": "Signal investigation",
                    "content": {"mechanism": "Read the original chunk before inference."},
                    "evidence_ids": ["norm_signal", "chunk_signal"],
                    "confidence": 0.8,
                }
            ],
            "new_questions": ["Which independent source can falsify the claim?"],
            "next_actions": [],
            "uncertainties": ["Independent replication remains missing."],
            "stop_or_continue": "stop",
            "evidence_ids": ["norm_signal", "chunk_signal"],
        }

    monkeypatch.setattr(
        "getinfo.intelligence.research_action_loop.run_quality_checked_ai_agent",
        fake_quality_agent,
    )
    context = {
        "evidence": [
            {
                "id": "norm_signal",
                "evidence_type": "normalized_event",
                "source_url": "https://example.com/signal",
                "title": "Signal",
                "layer": "fact",
                "privacy_level": "public",
            }
        ],
        "document_chunks": [
            {
                "id": "chunk_signal",
                "document_id": "doc_signal",
                "text": "Claim-bearing original text.",
                "title": "Signal source",
                "source_url": "https://example.com/signal",
                "source_type": "official",
                "privacy_scope": "public",
            }
        ],
        "research_idea": {"id": "idea_signal", "title": "Signal idea"},
        "hypotheses": [
            {
                "id": "hypothesis_signal",
                "title": "A falsifiable hypothesis",
                "layer": "inference",
                "confidence": 0.6,
            }
        ],
        "method_patterns": [
            {
                "id": "pattern_signal",
                "name": "Verifier loop",
                "pattern_type": "autoresearch",
            }
        ],
    }
    action = {
        "id": "action_signal",
        "candidate_id": "candidate_signal",
        "action_kind": "investigate_evidence",
        "objective": "Investigate the signal from original evidence.",
        "evidence_ids": ["norm_signal", "chunk_signal"],
        "execution_mode": "delegate_exploration",
        "worker_agent_id": "research_do_source_worker",
        "success_criteria": ["emit an evidence ledger"],
        "expected_artifact_types": ["evidence_investigation_brief"],
    }

    _default_worker(
        action=action,
        topic={"id": "topic_signal", "title": "Signal"},
        context=context,
        run_id="worker_context_promotion",
        artifact_dir=tmp_path,
        ai_mode="dynamic",
    )

    pack = captured["evidence_pack"]
    contract = captured["output_contract"]
    assert contract["_allow_empty_fields"] == ["next_actions"]
    assert contract["outputs"]["type"] == "array"
    assert contract["outputs"]["items"]["type"] == "object"
    assert contract["outputs"]["items"]["properties"]["artifact_type"] == {
        "type": "string",
        "enum": ["evidence_investigation_brief"],
    }
    assert contract["outputs"]["items"]["properties"]["content"] == {
        "type": "object",
        "additionalProperties": True,
    }
    assert contract["next_actions"]["type"] == "array"
    assert contract["next_actions"]["items"]["type"] == "object"
    assert set(contract["next_actions"]["items"]["required"]) == {
        "action_kind",
        "objective",
        "evidence_ids",
    }
    assert pack["document_chunks"][0]["id"] == "chunk_signal"
    assert pack["source_documents"][0]["id"] == "doc_signal"
    assert pack["prior_analysis"]["hypotheses"][0]["id"] == "hypothesis_signal"
    assert pack["verification_context"]["action_registry"][0]["id"] == "action_signal"
    registry = {
        item["id"]: item
        for item in pack["verification_context"]["evidence_registry"]
    }
    assert registry["chunk_signal"]["evidence_type"] == "document_chunk"
    assert registry["hypothesis_signal"]["layer"] == "inference"
    assert registry["pattern_signal"]["evidence_type"] == "method_pattern"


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


def test_do_agent_reuses_validated_actions_when_the_same_run_resumes(tmp_path: Path) -> None:
    worker_calls: list[str] = []

    def counting_worker(**kwargs: Any) -> dict[str, Any]:
        worker_calls.append(str(kwargs["action"]["id"]))
        return _worker(**kwargs)

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        first = run_research_action_loop(
            conn,
            run_id="resumable_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=_planner,
            worker=counting_worker,
        )
        first_worker_calls = list(worker_calls)
        first_rows = conn.execute(
            "SELECT id, status, action_json FROM research_action_items ORDER BY id"
        ).fetchall()

        second = run_research_action_loop(
            conn,
            run_id="resumable_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=_planner,
            worker=counting_worker,
        )
        second_rows = conn.execute(
            "SELECT id, status, action_json FROM research_action_items ORDER BY id"
        ).fetchall()

    assert first["completed_action_count"] > 0
    assert first["delegated_action_count"] > 0
    assert worker_calls == first_worker_calls
    assert second["completed_action_count"] == first["completed_action_count"]
    assert second["delegated_action_count"] == first["delegated_action_count"]
    assert second["resumed_action_count"] == (
        first["completed_action_count"] + first["delegated_action_count"]
    )
    assert [(row["id"], row["status"], row["action_json"]) for row in second_rows] == [
        (row["id"], row["status"], row["action_json"]) for row in first_rows
    ]


def test_do_agent_refreshes_only_requested_action_from_verified_pass_portfolio(
    tmp_path: Path,
    monkeypatch,
) -> None:
    first_worker_calls: list[str] = []

    def first_worker(**kwargs: Any) -> dict[str, Any]:
        first_worker_calls.append(str(kwargs["action"]["id"]))
        return _worker(**kwargs)

    def planner_must_not_run(**_: Any) -> dict[str, Any]:
        raise AssertionError("a verified portfolio was needlessly replanned")

    refreshed_worker_calls: list[str] = []

    def refresh_worker(**kwargs: Any) -> dict[str, Any]:
        refreshed_worker_calls.append(str(kwargs["action"]["id"]))
        payload = _worker(**kwargs)
        payload["outputs"][0]["content"]["refresh_marker"] = (
            "Revalidated after the primary context boundary changed."
        )
        return payload

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        first = run_research_action_loop(
            conn,
            run_id="targeted_refresh_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=_planner,
            worker=first_worker,
        )
        refresh_action_id = first_worker_calls[0]
        before_row = conn.execute(
            "SELECT action_json FROM research_action_items WHERE id=?",
            (refresh_action_id,),
        ).fetchone()
        before_path = Path(
            json.loads(before_row["action_json"])["outcome"]["artifact_paths"][0]
        )
        monkeypatch.setenv(
            "GETINFO_RESEARCH_ACTION_REFRESH_IDS",
            refresh_action_id,
        )
        second = run_research_action_loop(
            conn,
            run_id="targeted_refresh_run",
            artifact_dir=tmp_path,
            topic_limit=1,
            planner=planner_must_not_run,
            worker=refresh_worker,
        )
        after_row = conn.execute(
            "SELECT action_json FROM research_action_items WHERE id=?",
            (refresh_action_id,),
        ).fetchone()
        after_path = Path(
            json.loads(after_row["action_json"])["outcome"]["artifact_paths"][0]
        )
        version_rows = conn.execute(
            "SELECT uri FROM artifacts WHERE raw_json LIKE ? ORDER BY created_at",
            (f'%"action_id": "{refresh_action_id}"%',),
        ).fetchall()

    assert first["status"] == "pass"
    assert second["status"] == "pass"
    assert second["resumed_portfolio_topic_count"] == 1
    assert second["requested_refresh_action_count"] == 1
    assert refreshed_worker_calls == [refresh_action_id]
    assert before_path != after_path
    assert before_path.is_file()
    assert after_path.is_file()
    assert {Path(row["uri"]) for row in version_rows} == {before_path, after_path}
    assert second["resumed_action_count"] == (
        first["completed_action_count"] + first["delegated_action_count"] - 1
    )


def test_do_agent_resumes_the_exact_partial_portfolio_without_replanning(
    tmp_path: Path,
) -> None:
    fail_learning_once = True
    second_run_worker_kinds: list[str] = []

    def two_action_planner(**kwargs: Any) -> dict[str, Any]:
        selected = [
            next(
                item
                for item in kwargs["candidates"]
                if item["action_kind"] == action_kind
            )
            for action_kind in ("build_learning_module", "transfer_method")
        ]
        return {
            "portfolio_thesis": "Pair one learning object with one method-transfer object.",
            "selected_candidate_ids": [item["candidate_id"] for item in selected],
            "priority_overrides": {},
            "additional_actions": [],
            "stop_conditions": ["Both required research objects pass their artifact contracts."],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            "_quality": {"status": "pass", "score": 1.0, "semantic_score": 1.0},
        }

    def first_worker(**kwargs: Any) -> dict[str, Any]:
        nonlocal fail_learning_once
        payload = _worker(**kwargs)
        if (
            kwargs["action"]["action_kind"] == "build_learning_module"
            and fail_learning_once
        ):
            fail_learning_once = False
            payload["outputs"][0]["artifact_type"] = "learning_module_preflight"
        return payload

    def planner_must_not_run(**_: Any) -> dict[str, Any]:
        raise AssertionError("a verified partial portfolio was needlessly replanned")

    def repair_worker(**kwargs: Any) -> dict[str, Any]:
        second_run_worker_kinds.append(str(kwargs["action"]["action_kind"]))
        return _worker(**kwargs)

    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        first = run_research_action_loop(
            conn,
            run_id="resume_partial_portfolio",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=2,
            max_rounds=1,
            planner=two_action_planner,
            worker=first_worker,
        )
        second = run_research_action_loop(
            conn,
            run_id="resume_partial_portfolio",
            artifact_dir=tmp_path,
            topic_limit=1,
            action_limit=2,
            max_rounds=1,
            planner=planner_must_not_run,
            worker=repair_worker,
        )

    assert first["status"] == "partial"
    assert first["completed_action_count"] == 1
    assert first["blocked_action_count"] == 1
    assert second["status"] == "pass"
    assert second["completed_action_count"] == 2
    assert second["blocked_action_count"] == 0
    assert second["resumed_action_count"] == 1
    assert second_run_worker_kinds == ["build_learning_module"]


def test_do_agent_can_bind_execution_to_explicit_analysis_topics(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn)
        now = utc_now()
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_unselected', 'Unselected newer topic', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
               idea_json, created_at, updated_at)
            VALUES ('idea_unselected', 'topic_unselected', 'topic_bound_actions',
                    'Unselected idea', 'candidate', 0.99,
                    '["event_autoresearch"]',
                    '{"evidence_ids":["event_autoresearch"]}', ?, ?)
            """,
            (now, now),
        )
        conn.commit()

        result = run_research_action_loop(
            conn,
            run_id="topic_bound_actions",
            artifact_dir=tmp_path,
            topic_limit=3,
            topic_ids=("topic_autoresearch",),
            planner=_planner,
            worker=_worker,
        )
        action_topics = {
            row["topic_id"]
            for row in conn.execute("SELECT DISTINCT topic_id FROM research_action_items").fetchall()
        }

    assert result["topic_count"] == 1
    assert action_topics == {"topic_autoresearch"}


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
