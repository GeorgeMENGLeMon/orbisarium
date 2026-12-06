from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.information_neurons import build_information_neurons
from getinfo.intelligence.source_universe import plan_source_universe_coverage
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def test_source_universe_materializes_sources_topics_and_exploration_tasks(tmp_path: Path) -> None:
    config = {
        "defaults": {"status": "candidate", "privacy_scope": "public", "priority": "p1"},
        "domains": [
            {
                "id": "domain_test",
                "title": "Test research world",
                "topic_ids": ["topic_test_world", "topic_test_methods"],
                "rationale": "Cover the whole research world, not one feed.",
                "families": [
                    {
                        "id": "family_test_opportunity",
                        "title": "Test opportunities",
                        "task_type": "opportunity_search",
                        "queries": [
                            "AI student developer competition grant credits",
                            "AI research internship open source maintainer credits",
                        ],
                        "seed_sources": [
                            {
                                "id": "src_test_developer_news",
                                "name": "Test Developer News",
                                "type": "developer_events",
                                "platform": "web",
                                "url": "https://example.com/developer",
                            }
                        ],
                    }
                ],
            }
        ],
    }
    config_path = tmp_path / "source-universe.yaml"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="source_universe_test",
            artifact_dir=tmp_path,
            config_path=config_path,
            limit_per_family=2,
        )
        topic_count = conn.execute("SELECT COUNT(*) FROM research_topics").fetchone()[0]
        source = conn.execute("SELECT * FROM sources WHERE id='src_test_developer_news'").fetchone()
        tasks = conn.execute(
            "SELECT * FROM exploration_tasks WHERE task_type='opportunity_search' ORDER BY query"
        ).fetchall()

    assert result["status"] == "pass"
    assert result["domain_count"] == 1
    assert result["family_count"] == 1
    assert result["seed_source_count"] == 1
    assert result["exploration_task_count"] == 2
    assert topic_count == 2
    assert source is not None
    assert len(tasks) == 2
    payloads = [json.loads(task["task_json"]) for task in tasks]
    assert all(payload["generated_by"] == "source_universe.plan" for payload in payloads)
    task_spec = payloads[0]["research_task_spec"]
    assert task_spec["task_type"] == "opportunity_search"
    assert "brave_web" in task_spec["provider_hints"]
    assert "deadline_or_application_window" in task_spec["evidence_expectations"]
    assert "eligibility" in task_spec["evidence_expectations"]
    assert "opportunity_watch" in task_spec["output_routes"]
    assert task_spec["followup_policy"]["missing_evidence_creates_followup"] is True
    assert tasks[0]["priority"] == "p0"
    assert (tmp_path / "source-universe-coverage.json").exists()
    assert (tmp_path / "source-universe.jsonl").exists()


def test_source_universe_planner_can_limit_a_golden_run_to_named_families(
    tmp_path: Path,
) -> None:
    config = {
        "defaults": {"status": "candidate", "privacy_scope": "public"},
        "domains": [
            {
                "id": "domain_kda",
                "title": "Kernel autoresearch",
                "topic_ids": ["topic_agent_runtime"],
                "families": [
                    {
                        "id": "family_kda_code",
                        "queries": ["kernel design agents repository"],
                        "seed_sources": [
                            {
                                "id": "src_kda",
                                "name": "KDA",
                                "type": "github_discussions",
                                "platform": "github",
                                "url": "https://github.com/mit-han-lab/kernel-design-agents",
                            }
                        ],
                    },
                    {
                        "id": "family_kda_paper",
                        "queries": ["FlashInfer-Bench paper"],
                        "seed_sources": [
                            {
                                "id": "src_kda_paper",
                                "name": "KDA paper",
                                "type": "paper_index",
                                "platform": "arxiv",
                                "url": "https://arxiv.org/abs/2601.00227",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "domain_unrelated",
                "title": "Unrelated",
                "topic_ids": ["topic_agent_runtime"],
                "families": [
                    {
                        "id": "family_unrelated",
                        "queries": ["unrelated paper"],
                        "seed_sources": [
                            {
                                "id": "src_unrelated",
                                "name": "Unrelated",
                                "type": "paper_index",
                                "platform": "arxiv",
                                "url": "https://arxiv.org/abs/2607.16184",
                            }
                        ],
                    }
                ],
            },
        ],
    }
    config_path = tmp_path / "source-universe.yaml"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="focused_source_universe",
            artifact_dir=tmp_path / "artifacts",
            config_path=config_path,
            domain_ids=("domain_kda",),
            family_ids=("family_kda_code",),
            limit_per_family=1,
        )
        source_ids = {
            row[0] for row in conn.execute("SELECT id FROM sources").fetchall()
        }
        task_payloads = [
            json.loads(row[0])
            for row in conn.execute("SELECT task_json FROM exploration_tasks").fetchall()
        ]

    assert result["domain_ids"] == ["domain_kda"]
    assert result["family_ids"] == ["family_kda_code"]
    assert result["domain_count"] == 1
    assert result["family_count"] == 1
    assert source_ids == {"src_kda"}
    assert {payload["family_id"] for payload in task_payloads} == {"family_kda_code"}


def test_governed_seed_partial_status_propagates_to_planner_result(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "source-universe.yaml"
    config_path.write_text(
        json.dumps({"defaults": {}, "domains": []}),
        encoding="utf-8",
    )
    governed_path = tmp_path / "source-universe-v2.yaml"
    governed_path.write_text("{}", encoding="utf-8")

    class _PartialService:
        def seed_from_config(self, config_path, *, repo_root):
            return {
                "status": "partial",
                "failed": 1,
                "failures": [{"source_id": "bad", "error": "invalid seed"}],
            }

    monkeypatch.setattr(
        "getinfo.intelligence.source_universe.SourceUniverseService.from_repo_config",
        lambda *args, **kwargs: _PartialService(),
    )

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="partial_governed_seed",
            artifact_dir=tmp_path / "artifacts",
            config_path=config_path,
            governed_config_path=governed_path,
        )

    assert result["status"] == "partial"
    assert result["governed_seed"]["failed"] == 1


def test_real_source_universe_tracks_actionable_opportunity_families(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    config_path = repo / "config" / "source-universe.yaml"

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="real_source_universe_opportunities",
            artifact_dir=tmp_path,
            config_path=config_path,
            limit_per_family=1,
        )
        sources = {
            row["id"]: row
            for row in conn.execute(
                """
                SELECT id, type, platform, collector, raw_json
                FROM sources
                WHERE id IN (
                  'src_apple_swift_student_challenge',
                  'src_google_summer_of_code',
                  'src_google_phd_fellowship',
                  'src_neurips_competitions',
                  'src_google_cloud_ai_startup',
                  'src_iclr',
                  'src_stanford_ai_lab',
                  'src_csc_scholarship',
                  'src_openai_codex_docs',
                  'src_bis_export_controls',
                  'src_openai_harness_engineering'
                )
                """
            )
        }
        tasks = conn.execute(
            """
            SELECT task_type, priority, task_json
            FROM exploration_tasks
            WHERE task_type = 'deadline_opportunity_monitor'
              AND task_json LIKE '%domain_developer_opportunities%'
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert result["domain_count"] >= 5
    assert result["seed_source_count"] >= 40
    assert set(sources) == {
        "src_apple_swift_student_challenge",
        "src_google_summer_of_code",
        "src_google_phd_fellowship",
        "src_neurips_competitions",
        "src_google_cloud_ai_startup",
        "src_iclr",
        "src_stanford_ai_lab",
        "src_csc_scholarship",
        "src_openai_codex_docs",
        "src_bis_export_controls",
        "src_openai_harness_engineering",
    }
    assert sources["src_google_summer_of_code"]["type"] == "developer_events"
    payloads = [json.loads(row["task_json"]) for row in tasks]
    family_ids = {payload["family_id"] for payload in payloads}
    assert {
        "student_competitions_grants",
        "ai_tooling_free_credits",
        "open_source_contributor_programs",
        "research_fellowships_residencies",
        "benchmark_challenge_trackers",
        "ai_startup_cloud_credit_programs",
        "student_scholarships_mobility_and_research_visits",
    }.issubset(family_ids)
    for payload in payloads:
        spec = payload["research_task_spec"]
        assert spec["task_type"] == "deadline_opportunity_monitor"
        assert "opportunity_watch" in spec["output_routes"]
        assert "calendar_reminder_candidates" in spec["output_routes"]
        assert "report_push" in spec["output_routes"]
        assert "deadline_or_application_window" in spec["evidence_expectations"]
        assert "timezone" in spec["evidence_expectations"]
        assert "eligibility" in spec["evidence_expectations"]
        assert "application_steps" in spec["evidence_expectations"]
        assert "reminder_or_followup_cadence" in spec["evidence_expectations"]
    assert any(row["priority"] == "p0" for row in tasks)


def test_real_source_universe_materializes_governed_lab_radar_tiers(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    config_path = repo / "config" / "source-universe.yaml"

    with _conn(tmp_path) as conn:
        plan_source_universe_coverage(
            conn,
            run_id="real_source_universe_lab_radar",
            artifact_dir=tmp_path,
            config_path=config_path,
            limit_per_family=1,
        )
        rows = conn.execute(
            """
            SELECT id, status, tier, raw_json
            FROM sources
            WHERE id IN (
              'src_openai_research',
              'src_sakana_ai_research',
              'src_ai2_research',
              'src_metr_research',
              'src_neolab_discovery_map'
            )
            """
        ).fetchall()
        lab_tasks = conn.execute(
            """
            SELECT task_json FROM exploration_tasks
            WHERE task_type='lab_strategy_backfill'
              AND task_json LIKE '%lab_radar%'
            """
        ).fetchall()

    sources = {row["id"]: row for row in rows}
    assert set(sources) == {
        "src_openai_research",
        "src_sakana_ai_research",
        "src_ai2_research",
        "src_metr_research",
        "src_neolab_discovery_map",
    }
    assert json.loads(sources["src_openai_research"]["raw_json"])["governance"]["lab_tier"] == "frontier_core"
    assert json.loads(sources["src_sakana_ai_research"]["raw_json"])["governance"]["lab_tier"] == "emerging_core"
    assert json.loads(sources["src_ai2_research"]["raw_json"])["governance"]["lab_tier"] == "academic_public"
    assert json.loads(sources["src_metr_research"]["raw_json"])["governance"]["lab_tier"] == "probation"
    discovery = json.loads(sources["src_neolab_discovery_map"]["raw_json"])
    assert discovery["governance"]["lab_tier"] == "discovery_only"
    assert discovery["governance"]["formal_evidence_allowed"] is False
    assert sources["src_neolab_discovery_map"]["status"] == "candidate"
    task_specs = [json.loads(row["task_json"])["research_task_spec"] for row in lab_tasks]
    assert task_specs
    for spec in task_specs:
        assert "official_lab_or_research_artifact" in spec["evidence_expectations"]
        assert "paper_report_or_technical_artifact" in spec["evidence_expectations"]
        assert "code_model_dataset_or_public_evaluation" in spec["evidence_expectations"]
        assert "independent_corroboration" in spec["evidence_expectations"]
        assert "source_discovery" in spec["output_routes"]


def test_real_source_universe_covers_research_methods_tools_policy_and_lab_talks(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    config_path = repo / "config" / "source-universe.yaml"

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="real_source_universe_broad_coverage",
            artifact_dir=tmp_path,
            config_path=config_path,
            limit_per_family=1,
        )
        tasks = conn.execute(
            """
            SELECT task_type, priority, task_json
            FROM exploration_tasks
            WHERE task_json LIKE '%domain_ai_tools_infrastructure_runtime%'
               OR task_json LIKE '%tax_law_labor_policy_and_geopolitics%'
               OR task_json LIKE '%research_harness_and_context_engineering_corpus%'
               OR task_json LIKE '%conference_cfp_and_programs%'
               OR task_json LIKE '%lab_talks_seminars_and_reading_lists%'
            """
        ).fetchall()
        sources = {
            row["id"]: row
            for row in conn.execute(
                """
                SELECT id, type, platform, raw_json
                FROM sources
                WHERE id IN (
                  'src_openai_codex_docs',
                  'src_google_gemini_cli',
                  'src_bis_export_controls',
                  'src_congress_gov',
                  'src_openai_harness_engineering',
                  'src_anthropic_context_engineering',
                  'src_stanford_ai_lab',
                  'src_papers_with_code_conferences'
                )
                """
            )
        }

    assert result["status"] == "pass"
    assert result["family_count"] >= 18
    assert set(sources) == {
        "src_openai_codex_docs",
        "src_google_gemini_cli",
        "src_bis_export_controls",
        "src_congress_gov",
        "src_openai_harness_engineering",
        "src_anthropic_context_engineering",
        "src_stanford_ai_lab",
        "src_papers_with_code_conferences",
    }
    payloads = [json.loads(row["task_json"]) for row in tasks]
    family_ids = {payload["family_id"] for payload in payloads}
    assert {
        "conference_cfp_and_programs",
        "lab_talks_seminars_and_reading_lists",
        "agent_runtime_release_channels",
        "eval_observability_and_model_ops",
        "tax_law_labor_policy_and_geopolitics",
        "research_harness_and_context_engineering_corpus",
    }.issubset(family_ids)
    by_family = {payload["family_id"]: payload["research_task_spec"] for payload in payloads}
    assert "opportunity_watch" in by_family["conference_cfp_and_programs"]["output_routes"]
    assert "research_invention" in by_family["agent_runtime_release_channels"]["output_routes"]
    assert "forecast_watchlist" in by_family["tax_law_labor_policy_and_geopolitics"]["output_routes"]
    assert "arxiv_api" in by_family["research_harness_and_context_engineering_corpus"]["provider_hints"]


def test_real_source_universe_tracks_person_owned_research_articles_as_first_class_objects(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    config_path = repo / "config" / "source-universe.yaml"

    with _conn(tmp_path) as conn:
        result = plan_source_universe_coverage(
            conn,
            run_id="real_source_universe_person_articles",
            artifact_dir=tmp_path,
            config_path=config_path,
            limit_per_family=1,
        )
        task = conn.execute(
            """
            SELECT task_type, priority, task_json
            FROM exploration_tasks
            WHERE task_type='person_article_backfill'
            """
        ).fetchone()
        sources = {
            row["id"]: row
            for row in conn.execute(
                """
                SELECT id, type, platform, raw_json
                FROM sources
                WHERE id IN (
                  'src_karpathy_homepage',
                  'src_simon_willison_blog',
                  'src_world_labs_blog',
                  'src_thariq_html_effectiveness'
                )
                """
            )
        }

    assert result["status"] == "pass"
    assert task is not None
    assert task["priority"] == "p0"
    payload = json.loads(task["task_json"])
    assert payload["family_id"] == "person_owned_research_articles"
    spec = payload["research_task_spec"]
    assert spec["task_type"] == "person_article_backfill"
    assert "author_owned_original_article" in spec["evidence_expectations"]
    assert "related_project_or_code" in spec["evidence_expectations"]
    assert "downstream_expert_reaction" in spec["evidence_expectations"]
    assert "people_graph" in spec["output_routes"]
    assert "research_invention" in spec["output_routes"]
    assert "github_repos" in spec["provider_hints"]
    assert "arxiv_api" in spec["provider_hints"]
    assert set(sources) == {
        "src_karpathy_homepage",
        "src_simon_willison_blog",
        "src_world_labs_blog",
        "src_thariq_html_effectiveness",
    }


def test_information_neuron_activation_generates_cross_domain_followup_task(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        for topic_id, title in [
            ("topic_world_model", "World model evaluation"),
            ("topic_ai_finance_policy", "AI finance policy"),
        ]:
            conn.execute(
                """
                INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p0', '{}', ?, ?)
                """,
                (topic_id, title, now, now),
            )
        for idx in range(12):
            norm_id = f"ne_world_{idx}"
            conn.execute(
                "INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json) VALUES (?, ?, ?, ?, ?)",
                (
                    norm_id,
                    f"raw_{idx}",
                    f"https://example.com/world/{idx}",
                    f"https://example.com/world/{idx}",
                    json.dumps({"title": f"World model signal {idx}"}, ensure_ascii=False),
                ),
            )
            for topic_id in ["topic_world_model", "topic_ai_finance_policy"]:
                conn.execute(
                    """
                    INSERT INTO topic_evidence
                      (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                       layer, privacy_level, observed_at, raw_json)
                    VALUES (?, ?, 'normalized_event', ?, 'src_test', ?, 96, 'fact', 'public', ?, '{}')
                    """,
                    (
                        f"te_{topic_id}_{idx}",
                        topic_id,
                        norm_id,
                        f"https://example.com/world/{idx}",
                        now,
                    ),
                )
        result = build_information_neurons(
            conn,
            run_id="neuron_followup_test",
            artifact_dir=tmp_path,
            topic_limit=5,
        )
        tasks = conn.execute(
            """
            SELECT * FROM exploration_tasks
            WHERE task_type IN ('neuron_cross_domain_deepening', 'neuron_gap_deepening')
            """
        ).fetchall()
        synapses = conn.execute(
            "SELECT * FROM information_synapses WHERE synapse_type='outgoing_neuron_deepening'"
        ).fetchall()

    assert result["status"] == "pass"
    assert result["generated_task_count"] >= 1
    assert result["states"].get("firing", 0) >= 1
    assert len(tasks) >= 1
    assert len(synapses) >= 1
    payload = json.loads(tasks[0]["task_json"])
    assert payload["generated_by"] == "information_neurons.build"
    assert "activation_score" in payload


def test_activated_information_neuron_generates_source_coverage_gap_expansion(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_single_x_channel', 'Single X Channel', 'personal_x', 'x', 'candidate', 2, NULL, 'fixture', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_autoresearch_method', 'Autoresearch methodology', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        for idx in range(10):
            norm_id = f"ne_autoresearch_{idx}"
            conn.execute(
                "INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json) VALUES (?, ?, ?, ?, ?)",
                (
                    norm_id,
                    f"raw_auto_{idx}",
                    f"https://x.example.com/autoresearch/{idx}",
                    f"https://x.example.com/autoresearch/{idx}",
                    json.dumps({"title": f"Autoresearch signal {idx}"}, ensure_ascii=False),
                ),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, 'topic_autoresearch_method', 'normalized_event', ?, 'src_single_x_channel',
                        ?, 94, 'commentary', 'public', ?, '{}')
                """,
                (
                    f"te_autoresearch_{idx}",
                    norm_id,
                    f"https://x.example.com/autoresearch/{idx}",
                    now,
                ),
            )
        result = build_information_neurons(
            conn,
            run_id="source_gap_test",
            artifact_dir=tmp_path,
            topic_limit=3,
        )
        task = conn.execute(
            """
            SELECT *
            FROM exploration_tasks
            WHERE topic_id = 'topic_autoresearch_method'
              AND task_type = 'source_universe_gap_expansion'
            """
        ).fetchone()
        synapse = conn.execute(
            """
            SELECT *
            FROM information_synapses
            WHERE synapse_type = 'source_coverage_gap_expansion'
            """
        ).fetchone()
        neuron = conn.execute(
            """
            SELECT neuron_json
            FROM information_neurons
            WHERE ref_id = 'topic_autoresearch_method'
            """
        ).fetchone()

    assert result["status"] == "pass"
    assert result["generated_task_count"] >= 1
    assert task is not None
    assert task["priority"] == "p0"
    payload = json.loads(task["task_json"])
    assert payload["generated_by"] == "information_neurons.source_coverage_gap"
    assert "official_or_primary_source" in payload["research_task_spec"]["evidence_expectations"]
    assert "opportunity_watch" in payload["research_task_spec"]["output_routes"]
    assert "too_few_distinct_sources" in payload["coverage"]["gaps"]
    assert "too_few_source_types" in payload["coverage"]["gaps"]
    assert synapse is not None
    neuron_json = json.loads(neuron["neuron_json"])
    assert neuron_json["source_coverage"]["distinct_source_count"] == 1
    assert neuron_json["branches"]["generated_source_coverage_task_id"] == task["id"]
