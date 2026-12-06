from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.expert_lens_backlog_executor import run_expert_lens_backlog_executor
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _write_profile_config(repo: Path, runtime: Path) -> None:
    config_dir = repo / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "runtime-profiles.yaml").write_text(
        json.dumps(
            {
                "default_profile": "vps_public",
                "profiles": {
                    "vps_public": {
                        "home": str(runtime),
                        "runtime_state_db": "{home}/data/runtime.sqlite",
                        "capabilities": {"systemd_timers": True, "private_browser_sources": False},
                    }
                },
                "paths": {
                    "repo": "{repo}",
                    "artifacts": "{home}/artifacts/runs",
                    "reports": "{home}/artifacts/reports",
                    "cache": "{home}/data/cache",
                    "data": "{home}/data",
                    "secrets": "{home}/secrets",
                    "browser_profiles": "{home}/secrets/browser-profiles",
                    "backups": "{home}/backups",
                    "logs": "{home}/logs",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (config_dir / "exploration-depth-policy.yaml").write_text(json.dumps({"defaults": {}}), encoding="utf-8")


def _seed_bridge_task(db_path: Path) -> None:
    init_sqlite(db_path)
    now = utc_now()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_expert_lens_depth_backlog', 'Expert Lens Depth Backlog', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (?, 'topic_expert_lens_depth_backlog', NULL, 'expert_corpus_backfill',
                    'candidate', 'p0', 'public', ?, ?, ?, ?, ?)
            """,
            (
                "task_bridge_lens",
                "Andrej Karpathy public work minimal systems agents papers GitHub",
                "Backfill expert corpus from depth evaluator.",
                json.dumps(
                    {
                        "generated_by": "expert_lens_depth_bridge",
                        "lens_id": "minimal_builder_systems_lens",
                        "source_person_id": "person_andrej_karpathy",
                        "person_identity": {
                            "canonical_name": "Andrej Karpathy",
                            "aliases": ["Karpathy"],
                        },
                        "source_ids": ["src_karpathy_homepage", "src_karpathy_github"],
                        "provider_hints": ["github_repos", "arxiv_api", "openalex", "brave_web"],
                    },
                    ensure_ascii=False,
                ),
                now,
                now,
            ),
        )
        conn.commit()


def test_expert_lens_backlog_executor_runs_targeted_bridge_tasks(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    _seed_bridge_task(runtime / "data" / "runtime.sqlite")

    called: list[str] = []

    def make_provider(provider_name: str):
        def _provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            called.append(provider_name)
            return [
                {
                    "provider": provider_name,
                    "title": f"{provider_name} evidence for {query}",
                    "url": f"https://example.com/{provider_name}/karpathy-depth-bridge",
                    "summary": (
                        "Evidence about minimal systems, agent workflow, implementation, "
                        "benchmarks, papers, and reproducible research loops."
                    ),
                    "source_type": "github_repo" if provider_name == "github_repos" else "paper_index",
                    "raw": {
                        "query": query,
                        "provider": provider_name,
                        "authors": ["Andrej Karpathy"],
                        "identity_verification": {
                            "authority": "operator_verified",
                            "verified": True,
                            "source_family_verified": True,
                        },
                    },
                    "published_at": "2026-06-17",
                    "score_hint": 0.8,
                }
            ]

        return _provider

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: make_provider(name) for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )

    def fake_ai(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "The governed expert-corpus fixture has sufficient evidence.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        evidence = kwargs.get("evidence_pack", {}).get("evidence", [])
        urls = [str(item["url"]) for item in evidence if isinstance(item, dict) and item.get("url")]
        return {
            "title": "Expert corpus synthesis",
            "summary": "Grounded expert corpus bridge synthesis.",
            "hypotheses": [
                {"title": "The corpus supports a bounded operator update.", "evidence_urls": urls[:3], "confidence": 0.7}
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_ai)

    result = run_expert_lens_backlog_executor(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:00:00+00:00",
        run_id="executor_test",
        limit=1,
        budget_points=4,
        max_rounds=1,
        max_results_per_provider=1,
        ai_mode="off",
    )

    assert result["status"] == "pass"
    assert result["schedule"]["queued_count"] == 1
    assert result["execution"]["completed"] == 1
    assert result["execution"]["inserted_event_count"] >= 1
    assert result["after"]["expertCorpusDocumentCount"] >= result["before"]["expertCorpusDocumentCount"] + 2
    assert result["after"]["expertIdeaSignatureCount"] >= result["before"]["expertIdeaSignatureCount"] + 2
    assert result["after"]["sourceDocumentCount"] >= result["before"]["sourceDocumentCount"]
    assert "github_repos" in called
    assert "arxiv_api" in called
    assert Path(result["artifactPath"]).exists()
    assert Path(result["runArtifactPath"]).exists()

    with sqlite3.connect(runtime / "data" / "runtime.sqlite") as conn:
        conn.row_factory = sqlite3.Row
        task_status = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_bridge_lens'").fetchone()[0]
        doc_rows = conn.execute(
            """
            SELECT lens_id, source_person_id, document_type
            FROM expert_corpus_documents
            WHERE raw_json LIKE '%expert_corpus_backfill%'
            """
        ).fetchall()

    assert task_status == "completed"
    assert {row["lens_id"] for row in doc_rows} == {"minimal_builder_systems_lens"}
    assert {row["source_person_id"] for row in doc_rows} == {"person_andrej_karpathy"}
