from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.source_universe_activation import run_source_universe_activation


def _write_config(path: Path) -> Path:
    config = {
        "defaults": {"status": "candidate", "privacy_scope": "public", "priority": "p1"},
        "domains": [
            {
                "id": "domain_test_opportunities",
                "title": "Test opportunities",
                "topic_ids": ["topic_test_opportunities"],
                "rationale": "Find actionable opportunities, not only news.",
                "families": [
                    {
                        "id": "family_public_opportunities",
                        "title": "Public opportunities",
                        "task_type": "deadline_opportunity_monitor",
                        "priority": "p0",
                        "queries": [
                            "AI student developer competition grant cloud credits",
                            "open source maintainer AI coding credits",
                        ],
                        "seed_sources": [
                            {
                                "id": "src_test_public_developer_news",
                                "name": "Test Public Developer News",
                                "type": "developer_events",
                                "platform": "web",
                                "url": "https://example.com/developer-news",
                            }
                        ],
                    },
                    {
                        "id": "family_private_browser",
                        "title": "Private browser hints",
                        "task_type": "private_browser_followup",
                        "privacy_scope": "private_personalized",
                        "queries": ["logged-in personal feed AI research hints"],
                    },
                ],
            }
        ],
    }
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def test_source_universe_activation_materializes_and_schedules_public_tasks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    config_path = _write_config(tmp_path / "source-universe.yaml")

    result = run_source_universe_activation(
        repo_root=repo,
        profile_name="local_dev",
        config_path=config_path,
        timestamp="2026-06-17T00:00:00+00:00",
        run_id="activation_test",
        limit_per_family=2,
        schedule_limit=10,
        budget_points=10,
        execute_private=False,
    )

    assert result["status"] == "pass"
    assert result["checks"]["runtime_db_available"] is True
    assert result["checks"]["planned_tasks"] is True
    assert result["checks"]["task_specs_present"] is True
    assert result["checks"]["public_tasks_queued"] is True
    assert result["checks"]["opportunity_tasks_prioritized"] is True
    assert result["checks"]["private_tasks_not_auto_queued"] is True
    assert result["plan"]["exploration_task_count"] == 3
    assert result["schedule"]["queued_count"] == 2
    assert result["summary"]["sourceUniverseTaskCount"] == 3
    assert result["summary"]["taskSpecCount"] == 3
    assert result["summary"]["queuedPublicTaskCount"] == 2
    assert result["summary"]["queuedPrivateTaskCount"] == 0
    assert result["summary"]["p0OpportunityTaskCount"] == 2
    assert result["sourceRegistryGap"]["status"] == "pass"
    assert result["sourceRegistryGap"]["seedSourceCount"] == 1
    assert result["sourceRegistryGap"]["missingRegistrySourceCount"] == 1
    assert result["sourceRegistryGap"]["missingSources"][0]["id"] == "src_test_public_developer_news"
    assert result["sourceRegistryGap"]["proposal"]["type"] == "source_registry_promotion_proposal"
    assert result["sourceRegistryPromotion"]["status"] == "proposal_created"
    assert result["sourceRegistryPromotion"]["candidateEntryCount"] == 1
    assert result["sourceRegistryPromotion"]["promotionNoteWritten"] is True
    proposal_path = Path(str(result["sourceRegistryPromotionArtifactPath"]))
    assert proposal_path.exists()
    proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
    assert proposal["status"] == "proposal"
    assert proposal["targetType"] == "source_registry_entries"
    assert proposal["requiresHumanApproval"] is True
    assert proposal["activationAllowed"] is False
    assert proposal["productionMutationAllowed"] is False
    assert proposal["candidateEntries"][0]["id"] == "src_test_public_developer_news"
    assert proposal["candidateEntries"][0]["status"] == "candidate"
    assert proposal["candidateEntries"][0]["branches"] == ["opportunity_watch"]
    assert proposal["candidateEntries"][0]["promotion_note_required"] is True

    artifact_path = Path(str(result["artifactPath"]))
    assert artifact_path.exists()
    assert Path(str(result["sourceRegistryGapArtifactPath"])).exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["status"] == "pass"
    assert payload["sourceRegistryGap"]["missingRegistrySourceCount"] == 1
    assert Path(payload["runArtifactDir"], "source-universe-coverage.json").exists()
    assert Path(payload["runArtifactDir"], "exploration-backlog-schedule.json").exists()

    with sqlite3.connect(result["runtimeStateDb"]) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, task_json
            FROM exploration_tasks
            ORDER BY privacy_scope, query
            """
        ).fetchall()
        notes = conn.execute(
            "SELECT target_type, decision FROM promotion_notes WHERE target_type='source_registry_entries'"
        ).fetchall()
    public_rows = [row for row in rows if row["privacy_scope"] == "public"]
    private_rows = [row for row in rows if row["privacy_scope"] != "public"]
    assert {row["status"] for row in public_rows} == {"queued"}
    assert {row["priority"] for row in public_rows} == {"p0"}
    assert {row["status"] for row in private_rows} == {"candidate"}
    task_spec = json.loads(public_rows[0]["task_json"])["research_task_spec"]
    assert "brave_web" in task_spec["provider_hints"]
    assert "deadline_or_application_window" in task_spec["evidence_expectations"]
    assert "opportunity_watch" in task_spec["output_routes"]
    assert len(notes) == 1
    assert notes[0]["decision"] == "proposal"


def test_source_universe_activation_passes_when_public_tasks_already_completed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    config_path = _write_config(tmp_path / "source-universe.yaml")

    first = run_source_universe_activation(
        repo_root=repo,
        profile_name="local_dev",
        config_path=config_path,
        timestamp="2026-06-17T00:00:00+00:00",
        run_id="activation_completed_seed",
        limit_per_family=2,
        schedule_limit=10,
        budget_points=10,
        execute_private=False,
    )
    with sqlite3.connect(first["runtimeStateDb"]) as conn:
        conn.execute(
            """
            UPDATE exploration_tasks
            SET status='completed'
            WHERE privacy_scope='public'
              AND json_extract(task_json, '$.generated_by')='source_universe.plan'
            """
        )
        conn.commit()

    second = run_source_universe_activation(
        repo_root=repo,
        profile_name="local_dev",
        config_path=config_path,
        timestamp="2026-06-17T01:00:00+00:00",
        run_id="activation_completed_repeat",
        limit_per_family=2,
        schedule_limit=10,
        budget_points=10,
        execute_private=False,
    )

    assert second["status"] == "pass"
    assert second["checks"]["public_tasks_queued"] is True
    assert second["summary"]["queuedPublicTaskCount"] == 0
    assert second["summary"]["completedPublicTaskCount"] == 2
    assert second["schedule"]["queued_count"] == 0


def test_source_universe_activation_preserves_richer_registry_adapter_fields(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    config_path = _write_config(tmp_path / "source-universe.yaml")

    first = run_source_universe_activation(
        repo_root=repo,
        profile_name="local_dev",
        config_path=config_path,
        timestamp="2026-06-17T00:00:00+00:00",
        run_id="activation_rich_registry_seed",
        limit_per_family=2,
        schedule_limit=10,
        budget_points=10,
        execute_private=False,
    )
    rich_payload = {
        "url": "https://stale.example.com/one-old-entry",
        "query": "site:example.com AI challenge",
        "branch": "opportunity_watch",
        "roles": ["student", "researcher"],
        "watch_repos": ["example/research-runtime"],
        "max_results": 25,
        "source_universe": {"family_id": "legacy_family"},
    }
    with sqlite3.connect(first["runtimeStateDb"]) as conn:
        conn.execute(
            "UPDATE sources SET raw_json=? WHERE id='src_test_public_developer_news'",
            (json.dumps(rich_payload),),
        )
        conn.commit()

    run_source_universe_activation(
        repo_root=repo,
        profile_name="local_dev",
        config_path=config_path,
        timestamp="2026-06-17T01:00:00+00:00",
        run_id="activation_rich_registry_repeat",
        limit_per_family=2,
        schedule_limit=10,
        budget_points=10,
        execute_private=False,
    )

    with sqlite3.connect(first["runtimeStateDb"]) as conn:
        raw_json = conn.execute(
            "SELECT raw_json FROM sources WHERE id='src_test_public_developer_news'"
        ).fetchone()[0]
    payload = json.loads(raw_json)
    assert payload["url"] == "https://example.com/developer-news"
    assert payload["query"] == "site:example.com AI challenge"
    assert payload["branch"] == "opportunity_watch"
    assert payload["roles"] == ["student", "researcher"]
    assert payload["watch_repos"] == ["example/research-runtime"]
    assert payload["max_results"] == 25
    assert payload["source_universe"]["family_id"] == "family_public_opportunities"
