from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.exploration_loop import _critique, run_exploration_loop
from getinfo.intelligence.exploration_policy import (
    load_exploration_depth_policy,
    resolve_exploration_depth_budget,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import read_jsonl, utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "depth-policy.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_depth', 'Depth Policy Topic', 'active', 'p0', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    return conn


def _insert_queued_task(
    conn: sqlite3.Connection,
    *,
    task_type: str,
    priority: str = "p0",
    generated_by: str = "information_neurons.build",
    query: str = "world model research opportunity",
) -> None:
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES ('task_depth', 'topic_depth', NULL, ?, 'queued', ?, 'public',
                ?, 'Depth-policy fixture task.', ?, ?, ?)
        """,
        (
            task_type,
            priority,
            query,
            json.dumps({"generated_by": generated_by}, ensure_ascii=False),
            utc_now(),
            utc_now(),
        ),
    )
    conn.commit()


def _install_successful_ai(monkeypatch, *, converge_after: int = 1) -> None:
    critic_calls = 0

    def fake_ai(**kwargs):
        nonlocal critic_calls
        if kwargs["agent_id"] == "exploration_critic":
            critic_calls += 1
            fallback = dict(kwargs.get("fallback") or {})
            converged = critic_calls >= converge_after
            return {
                "gaps": [] if converged else list(fallback.get("gaps", ())),
                "follow_up_queries": [] if converged else list(fallback.get("follow_up_queries", ())),
                "converged": converged,
                "reason": "Governed depth-policy fixture critic.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        evidence = kwargs.get("evidence_pack", {}).get("evidence", [])
        urls = [
            str(item.get("url"))
            for item in evidence
            if isinstance(item, dict) and str(item.get("url") or "").startswith("http")
        ]
        return {
            "title": "Depth-policy synthesis",
            "summary": "Grounded synthesis for the adaptive exploration fixture.",
            "hypotheses": [
                {
                    "title": "Adaptive exploration collected sufficient bounded evidence.",
                    "evidence_urls": urls[:3],
                    "confidence": 0.7,
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_ai)


def test_resolve_exploration_depth_budget_deepens_neuron_tasks() -> None:
    policy = load_exploration_depth_policy("config/exploration-depth-policy.yaml")
    task = {
        "task_type": "neuron_cross_domain_deepening",
        "priority": "p0",
        "task_json": json.dumps({"generated_by": "information_neurons.build"}),
    }

    budget = resolve_exploration_depth_budget(
        task,
        policy=policy,
        default_max_rounds=3,
        default_max_results_per_provider=4,
    )

    assert budget["max_rounds"] == 8
    assert budget["max_results_per_provider"] == 8
    assert budget["min_distinct_sources"] == 8
    assert budget["max_follow_up_queries"] == 6
    assert "generated_by:information_neurons.build" in budget["reasons"]


def test_resolve_exploration_depth_budget_honors_explicit_contract_hard_cap() -> None:
    policy = load_exploration_depth_policy("config/exploration-depth-policy.yaml")
    task = {
        "task_type": "expert_corpus_backfill",
        "priority": "p0",
        "task_json": json.dumps({"generated_by": "expert_corpus.activate"}),
    }

    budget = resolve_exploration_depth_budget(
        task,
        policy=policy,
        default_max_rounds=2,
        default_max_results_per_provider=4,
        hard_max_rounds=2,
    )

    assert budget["max_rounds"] == 2
    assert "contract_hard_max_rounds:2" in budget["reasons"]


def test_resolve_exploration_depth_budget_deepens_source_universe_gap_expansion() -> None:
    policy = load_exploration_depth_policy("config/exploration-depth-policy.yaml")
    task = {
        "task_type": "source_universe_gap_expansion",
        "priority": "p0",
        "task_json": json.dumps({"generated_by": "information_neurons.source_coverage_gap"}),
    }

    budget = resolve_exploration_depth_budget(
        task,
        policy=policy,
        default_max_rounds=3,
        default_max_results_per_provider=4,
    )

    assert budget["max_rounds"] >= 6
    assert budget["max_results_per_provider"] >= 6
    assert budget["min_distinct_sources"] >= 6
    assert budget["min_rounds_before_convergence"] >= 2


def test_source_universe_gap_expansion_critique_generates_cross_source_followups() -> None:
    task = {
        "id": "task_source_gap",
        "topic_id": "topic_gap",
        "task_type": "source_universe_gap_expansion",
        "query": "autoresearch methodology",
        "task_json": json.dumps(
            {
                "research_task_spec": {
                    "evidence_expectations": [
                        "official_or_primary_source",
                        "paper_or_preprint",
                        "code_or_dataset",
                        "author_or_lab_signal",
                        "market_policy_or_opportunity_signal",
                        "counter_evidence",
                    ],
                    "output_routes": ["source_discovery", "opportunity_watch"],
                }
            },
            ensure_ascii=False,
        ),
    }
    evidence = [
        {
            "provider": "brave_web",
            "source_type": "personal_x",
            "title": "A high-signal social post about autoresearch",
            "url": "https://x.example.com/post/1",
            "summary": "Interesting commentary about an AI research automation idea.",
        }
    ]

    result = _critique(
        task=task,
        evidence=evidence,
        round_index=0,
        min_distinct_sources=6,
        min_rounds_before_convergence=2,
        max_rounds=6,
        max_follow_up_queries=6,
    )

    assert "missing_official_or_primary_source" in result["gaps"]
    assert "missing_paper_or_preprint" in result["gaps"]
    assert "missing_code_or_dataset" in result["gaps"]
    assert "missing_author_or_lab_signal" in result["gaps"]
    assert "missing_market_policy_or_opportunity_signal" in result["gaps"]
    assert "source_types_still_too_narrow" in result["gaps"]
    assert result["converged"] is False
    followups = " ".join(result["follow_up_queries"])
    assert "official" in followups
    assert "OpenAlex" in followups
    assert "GitHub" in followups
    assert "market policy" in followups


def test_deadline_opportunity_monitor_critique_requires_timezone_application_steps_and_reminders() -> None:
    task = {
        "id": "task_deadline_opportunity",
        "topic_id": "topic_opportunity",
        "task_type": "deadline_opportunity_monitor",
        "query": "AI student developer competition grant credits",
        "task_json": json.dumps(
            {
                "research_task_spec": {
                    "evidence_expectations": [
                        "official_or_direct_program_page",
                        "opening_date_or_current_status",
                        "deadline_or_application_window",
                        "timezone",
                        "eligibility",
                        "benefit_or_prize",
                        "application_steps",
                        "reminder_or_followup_cadence",
                    ],
                    "output_routes": [
                        "opportunity_watch",
                        "calendar_reminder_candidates",
                        "daily_flash",
                        "learning_action_queue",
                        "report_push",
                        "source_discovery",
                    ],
                }
            },
            ensure_ascii=False,
        ),
    }
    evidence = [
        {
            "provider": "brave_web",
            "source_type": "web_search",
            "title": "AI student competition",
            "url": "https://example.com/competition",
            "summary": "Students are eligible for a prize and free credits.",
        }
    ]

    result = _critique(
        task=task,
        evidence=evidence,
        round_index=1,
        min_distinct_sources=2,
        min_rounds_before_convergence=1,
        max_rounds=4,
        max_follow_up_queries=8,
    )

    assert "missing_deadline_or_application_window" in result["gaps"]
    assert "missing_deadline_timezone" in result["gaps"]
    assert "missing_application_steps" in result["gaps"]
    assert "missing_reminder_or_followup_cadence" in result["gaps"]
    followups = " ".join(result["follow_up_queries"])
    assert "deadline timezone" in followups
    assert "how to apply" in followups
    assert "calendar reminder" in followups


def test_exploration_loop_uses_adaptive_depth_policy_for_activated_neurons(tmp_path: Path, monkeypatch) -> None:
    _install_successful_ai(monkeypatch, converge_after=3)
    policy_path = tmp_path / "depth-policy.yaml"
    policy_path.write_text(
        json.dumps(
            {
                "defaults": {
                    "max_rounds": 1,
                    "max_results_per_provider": 1,
                    "min_distinct_sources": 1,
                    "max_follow_up_queries": 2,
                    "min_rounds_before_convergence": 0,
                },
                "task_type_rules": {
                    "neuron_cross_domain_deepening": {
                        "max_rounds": 3,
                        "max_results_per_provider": 2,
                        "min_distinct_sources": 2,
                        "max_follow_up_queries": 2,
                        "min_rounds_before_convergence": 2,
                    }
                },
                "generator_adjustments": {},
                "priority_adjustments": {},
                "caps": {
                    "max_rounds": 3,
                    "max_results_per_provider": 2,
                    "min_distinct_sources": 2,
                    "max_follow_up_queries": 2,
                },
            }
        ),
        encoding="utf-8",
    )
    calls: list[tuple[str, int]] = []

    def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        calls.append((query, max_results))
        return [
            {
                "provider": "fixture_provider",
                "title": f"Evidence {idx} for {query}",
                "url": f"https://example.com/{abs(hash((query, idx))) % 100000}",
                "summary": "Experiment benchmark evaluation market policy infrastructure implementation evidence.",
                "source_type": "paper_index" if idx == 0 else "code_repository",
                "raw": {
                    "query": query,
                    "idx": idx,
                    "identity_verification": {
                        "authority": "operator_verified",
                        "verified": True,
                        "source_family_verified": True,
                    },
                },
                "published_at": "2026-06-16",
                "score_hint": 0.8,
            }
            for idx in range(max_results)
        ]

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )

    with _conn(tmp_path) as conn:
        _insert_queued_task(conn, task_type="neuron_cross_domain_deepening")
        result = run_exploration_loop(
            conn,
            run_id="adaptive_depth_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            policy_path=policy_path,
        )
        run_row = conn.execute("SELECT raw_json FROM exploration_runs WHERE task_id='task_depth'").fetchone()

    assert result["completed"] == 1
    assert result["round_count"] == 3
    assert calls
    assert all(max_results == 2 for _, max_results in calls)
    run_payload = json.loads(run_row["raw_json"])
    assert run_payload["exploration_budget"]["max_rounds"] == 3
    assert run_payload["exploration_budget"]["min_rounds_before_convergence"] == 2
    trace_rows = read_jsonl(tmp_path / "exploration-loop.jsonl")
    round_rows = [row for row in trace_rows if row.get("event") == "exploration_round.completed"]
    assert len(round_rows) == 3
    assert all(row["budget"]["max_results_per_provider"] == 2 for row in round_rows)


def test_source_gap_exploration_materializes_discovered_source_candidates(tmp_path: Path, monkeypatch) -> None:
    _install_successful_ai(monkeypatch)
    def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        return [
            {
                "provider": "brave_web",
                "title": "Official autoresearch program note",
                "url": "https://example-lab.org/autoresearch",
                "summary": "Official lab note with research program and evaluation details.",
                "source_type": "official_blog",
                "raw": {
                    "query": query,
                    "identity_verification": {
                        "authority": "operator_verified",
                        "verified": True,
                        "source_family_verified": True,
                    },
                },
                "published_at": "2026-06-18",
                "score_hint": 0.72,
            },
            {
                "provider": "github_repos",
                "title": "example/autoresearch",
                "url": "https://github.com/example/autoresearch",
                "summary": "Code repository with benchmark and implementation.",
                "source_type": "github_repo",
                "raw": {
                    "query": query,
                    "identity_verification": {
                        "authority": "operator_verified",
                        "verified": True,
                        "source_family_verified": True,
                    },
                },
                "published_at": "2026-06-18",
                "score_hint": 0.74,
            },
        ][:max_results]

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    with _conn(tmp_path) as conn:
        task_json = {
            "generated_by": "information_neurons.source_coverage_gap",
            "research_task_spec": {
                "provider_hints": ["brave_web", "github_repos"],
                "evidence_expectations": ["official_or_primary_source", "code_or_dataset"],
                "output_routes": ["source_discovery", "topic_backfill", "research_invention"],
            },
        }
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_source_gap_candidates', 'topic_depth', NULL, 'source_universe_gap_expansion',
                    'queued', 'p0', 'public',
                    'autoresearch official code source expansion',
                    'Expand source coverage beyond one commentary channel.', ?, ?, ?)
            """,
            (json.dumps(task_json, ensure_ascii=False), utc_now(), utc_now()),
        )
        result = run_exploration_loop(
            conn,
            run_id="source_gap_candidate_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=2,
            require_queued=True,
            ai_mode="off",
            policy_path=None,
            generated_by="information_neurons.source_coverage_gap",
        )
        sources = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, name, type, platform, status, collector, raw_json
                FROM sources
                WHERE collector = 'deep_research_source_discovery'
                ORDER BY id
                """
            ).fetchall()
        ]
        source_evidence_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM topic_evidence
            WHERE topic_id = 'topic_depth'
              AND evidence_type = 'source_candidate'
            """
        ).fetchone()[0]

    assert result["completed"] == 1
    assert result["inserted_event_count"] >= 2
    assert len(sources) >= 2
    assert {source["status"] for source in sources} == {"candidate"}
    assert "github" in {source["platform"] for source in sources}
    assert "official_blog" in {source["type"] for source in sources}
    assert source_evidence_count >= 2
    raw_payloads = [json.loads(source["raw_json"]) for source in sources]
    assert all(payload["generated_by"] == "deep_research_source_discovery" for payload in raw_payloads)
    assert all(payload["task_id"] == "task_source_gap_candidates" for payload in raw_payloads)


def test_exploration_loop_dry_run_plans_adaptive_budget_without_network(tmp_path: Path, monkeypatch) -> None:
    def fail_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        raise AssertionError("dry-run exploration must not call network providers")

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: fail_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    with _conn(tmp_path) as conn:
        _insert_queued_task(
            conn,
            task_type="neuron_cross_domain_deepening",
            query="activated topic needs deepening",
        )
        result = run_exploration_loop(
            conn,
            run_id="dry_depth_test",
            artifact_dir=tmp_path,
            limit=1,
            require_queued=True,
            dry_run=True,
            policy_path="config/exploration-depth-policy.yaml",
        )
        status = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_depth'").fetchone()[0]

    assert result["status"] == "pass"
    assert result["dry_run"] is True
    assert result["planned_task_count"] == 1
    assert result["planned"][0]["budget"]["max_rounds"] >= 6
    assert status == "queued"
