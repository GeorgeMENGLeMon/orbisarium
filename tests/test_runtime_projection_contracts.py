from __future__ import annotations

from getinfo.utils import load_data


EXPERT_LENS_IDS = [
    "abstraction_generalization_lens",
    "agent_system_survey_lens",
    "agent_trajectory_react_lens",
    "minimal_builder_systems_lens",
    "representation_ablation_lens",
    "rl_experience_search_lens",
    "spatial_intelligence_human_lens",
    "world_model_causal_lens",
]


def _projection(contract_path: str) -> dict[str, object]:
    contract = load_data(contract_path)
    return contract["runtime_state"]["import_projection"]


def _model_routes(contract_path: str) -> list[dict[str, object]]:
    contract = load_data(contract_path)
    return contract["preflight"]["require_model_routes"]


def test_rapid_scan_uses_source_health_projection_without_historical_events() -> None:
    projection = _projection("contracts/rapid-scan.yaml")

    assert projection == {
        "mode": "projected",
        "source_types": [
            "personal_x",
            "x_official",
            "official_blog",
            "university_lab_news",
            "developer_platform",
            "paper_index",
            "github_repo",
            "github_org",
            "market_data",
        ],
    }


def test_exploration_and_experiment_contracts_use_dynamic_topic_projections() -> None:
    exploration = _projection("contracts/exploration-backlog.yaml")
    experiments = _projection("contracts/experiment-workbench.yaml")

    assert exploration == {
        "mode": "projected",
        "active_topic_limit": 4,
        "queued_exploration_topic_limit": 10,
        "context_limits": {
            "topic_evidence_per_topic": 80,
            "topic_timeline_per_topic": 80,
            "dossier_evidence_per_dossier": 160,
            "entity_edges_total": 2000,
            "source_documents_per_event": 1,
            "artifacts_per_raw_event": 2,
            "dossier_snapshots_per_dossier": 1,
            "exploration_tasks_per_topic": 40,
            "exploration_runs_per_topic": 4,
            "analysis_artifacts_per_topic": 1,
        },
    }
    assert experiments == {
        "mode": "projected",
        "experiment_topic_limit": 16,
        "context_limits": {
            "topic_evidence_per_topic": 80,
            "topic_timeline_per_topic": 80,
            "dossier_evidence_per_dossier": 120,
            "entity_edges_total": 1500,
            "source_documents_per_event": 2,
            "artifacts_per_raw_event": 2,
            "dossier_snapshots_per_dossier": 1,
            "exploration_tasks_per_topic": 30,
            "exploration_runs_per_topic": 5,
            "analysis_artifacts_per_topic": 2,
        },
    }


def test_exploration_contract_bounds_each_scheduled_execution_batch() -> None:
    contract = load_data("contracts/exploration-backlog.yaml")
    steps = {step["id"]: step for step in contract["steps"]}

    assert steps["schedule_source_universe_exploration"]["limit"] == 30
    assert steps["execute_source_universe_exploration"]["limit"] == 6
    assert steps["schedule_public_exploration_backlog"]["limit"] == 30
    assert steps["execute_queued_public_exploration"]["limit"] == 4
    assert steps["ground_exploration_documents"]["max_documents"] == 80
    assert steps["refresh_topics_after_exploration"]["max_events"] == 500


def test_ai_heavy_contracts_refresh_every_reasoning_health_binding_before_work() -> None:
    assert _model_routes("contracts/exploration-backlog.yaml") == [
        {
            "agent_id": "exploration_evidence_intake",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "exploration_critic",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "exploration_synthesizer",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    ]
    representative_routes = [
        {
            "agent_id": "source_coverage_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "exploration_critic",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "synthesis_forecast_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    ]
    assert _model_routes("contracts/research-institute-cycle.yaml") == representative_routes
    assert _model_routes("contracts/daily-heavy-intelligence.yaml") == representative_routes


def test_research_contracts_bound_topics_and_load_verified_expert_corpora() -> None:
    institute = _projection("contracts/research-institute-cycle.yaml")
    daily_heavy = _projection("contracts/daily-heavy-intelligence.yaml")

    assert institute == {
        "mode": "projected",
        "active_topic_limit": 10,
        "queued_exploration_topic_limit": 14,
        "experiment_topic_limit": 8,
        "lens_ids": EXPERT_LENS_IDS,
        "context_limits": {
            "topic_evidence_per_topic": 240,
            "topic_timeline_per_topic": 180,
            "dossier_evidence_per_dossier": 400,
            "entity_edges_total": 6000,
            "source_documents_per_event": 2,
            "artifacts_per_raw_event": 3,
            "dossier_snapshots_per_dossier": 2,
            "exploration_tasks_per_topic": 80,
            "exploration_runs_per_topic": 20,
            "analysis_artifacts_per_topic": 3,
        },
    }
    assert daily_heavy == {
        "mode": "projected",
        "active_topic_limit": 14,
        "queued_exploration_topic_limit": 14,
        "experiment_topic_limit": 8,
        "lens_ids": EXPERT_LENS_IDS,
        "source_types": [
            "personal_x",
            "x_official",
            "official_blog",
            "official_docs",
            "research_page",
            "paper_index",
            "github_repo",
            "github_org",
            "market_data",
            "community_forum",
            "community_search",
            "developer_events",
            "developer_platform",
            "university_lab_news",
            "research_seminar",
            "jobs_page",
        ],
        "context_limits": {
            "topic_evidence_per_topic": 240,
            "topic_timeline_per_topic": 180,
            "dossier_evidence_per_dossier": 400,
            "entity_edges_total": 6000,
            "source_documents_per_event": 2,
            "artifacts_per_raw_event": 3,
            "dossier_snapshots_per_dossier": 2,
            "exploration_tasks_per_topic": 80,
            "exploration_runs_per_topic": 20,
            "analysis_artifacts_per_topic": 3,
        },
    }


def test_collection_and_weekly_contracts_do_not_clone_full_runtime_history() -> None:
    x_timeline = _projection("contracts/x-timeline.yaml")
    discovery = _projection("contracts/source-discovery.yaml")
    daily = _projection("contracts/daily.yaml")
    weekly = _projection("contracts/weekly-curator.yaml")

    assert x_timeline == {
        "mode": "projected",
        "source_types": ["personal_x", "x_official"],
    }
    assert discovery == {
        "mode": "projected",
        "source_statuses": ["active", "probation", "candidate"],
        "active_topic_limit": 8,
        "context_limits": {
            "topic_evidence_per_topic": 80,
            "topic_timeline_per_topic": 60,
            "dossier_evidence_per_dossier": 100,
            "entity_edges_total": 1500,
            "source_documents_per_event": 1,
            "artifacts_per_raw_event": 2,
            "dossier_snapshots_per_dossier": 1,
            "exploration_tasks_per_topic": 30,
            "exploration_runs_per_topic": 5,
            "analysis_artifacts_per_topic": 2,
        },
    }
    assert daily == {
        "mode": "projected",
        "source_types": [
            "official_blog",
            "official_docs",
            "research_page",
            "university_lab_news",
            "research_seminar",
            "jobs_page",
            "developer_events",
            "developer_platform",
            "personal_blog",
        ],
        "active_topic_limit": 8,
        "context_limits": {
            "topic_evidence_per_topic": 100,
            "topic_timeline_per_topic": 80,
            "dossier_evidence_per_dossier": 120,
            "entity_edges_total": 1500,
            "source_documents_per_event": 1,
            "artifacts_per_raw_event": 2,
            "dossier_snapshots_per_dossier": 1,
            "exploration_tasks_per_topic": 30,
            "exploration_runs_per_topic": 5,
            "analysis_artifacts_per_topic": 2,
        },
    }
    assert weekly == {
        "mode": "projected",
        "source_statuses": ["active", "probation", "candidate", "paused"],
        "active_topic_limit": 20,
        "queued_exploration_topic_limit": 20,
        "experiment_topic_limit": 20,
        "lens_ids": EXPERT_LENS_IDS,
        "context_limits": {
            "topic_evidence_per_topic": 80,
            "topic_timeline_per_topic": 80,
            "dossier_evidence_per_dossier": 120,
            "entity_edges_total": 2000,
            "source_documents_per_event": 1,
            "artifacts_per_raw_event": 1,
            "dossier_snapshots_per_dossier": 1,
            "exploration_tasks_per_topic": 30,
            "exploration_runs_per_topic": 5,
            "analysis_artifacts_per_topic": 1,
        },
    }


def test_x_timeline_routes_only_fresh_event_candidates() -> None:
    contract = load_data("contracts/x-timeline.yaml")
    steps = {step["id"]: step for step in contract["steps"]}

    assert steps["build_x_candidate_queue"]["candidate_types"] == ["event"]
    assert steps["score_x_candidates"]["candidate_types"] == ["event"]


def test_production_coverage_canary_bounds_incidental_entity_graph_context() -> None:
    projection = _projection("contracts/production-coverage-canary.yaml")

    assert projection["context_limits"]["entity_edges_total"] == 500


def test_production_daily_research_contract_is_bounded_and_end_to_end() -> None:
    contract = load_data("contracts/production-daily-research.yaml")
    projection = contract["runtime_state"]["import_projection"]
    steps = {step["id"]: step for step in contract["steps"]}

    assert contract["id"] == "production_daily_research"
    assert contract["preflight"]["require_storage_guard"] is True
    assert contract["preflight"]["require_model_routes"] == [
        {
            "agent_id": "source_coverage_agent",
            "provider": "codex",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "exploration_critic",
            "provider": "codex",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "synthesis_forecast_agent",
            "provider": "codex",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "research_do_orchestrator_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "research_do_build_worker",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
        {
            "agent_id": "research_do_learning_worker",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    ]
    assert projection["mode"] == "projected"
    assert len(projection["source_ids"]) <= 40
    assert projection["recent_records_per_source"] == 3
    assert {
        "official_blog",
        "paper_index",
        "personal_x",
        "research_seminar",
        "jobs_page",
        "developer_events",
        "community_forum",
        "google_scholar",
    }.issubset(set(projection["source_types"]))
    assert projection["active_topic_limit"] == 8
    assert projection["experiment_topic_limit"] == 5

    collection_step = steps["scan_due_daily_public_sources"]
    assert collection_step["type"] == "source_dispatch.coverage_sweep"
    assert collection_step["limit_per_source"] == 2
    assert collection_step["max_batches"] == 2
    assert collection_step["max_sources"] == 24
    assert collection_step["max_per_host"] == 2
    assert collection_step.get("source_ids")
    assert len(collection_step["source_ids"]) <= 32
    assert collection_step["required_result_statuses"] == [
        "pass",
        "partial",
        "no_due_sources",
    ]

    x_step = steps["scan_selected_public_researcher_x"]
    assert x_step["type"] == "collector.x_sources"
    assert x_step["source_types"] == ["personal_x", "x_official"]
    assert "source_ids" not in x_step
    assert x_step["limit_per_source"] == 2
    assert x_step["required_result_statuses"] == ["pass", "partial"]

    assert steps["scan_recent_papers"]["max_results"] <= 5
    assert steps["scan_recent_papers"]["required_result_statuses"] == ["pass", "partial"]
    assert steps["build_daily_event_candidates"]["candidate_types"] == ["event"]
    assert "source_ids" not in steps["build_daily_event_candidates"]
    assert steps["score_daily_event_candidates"]["candidate_types"] == ["event"]
    assert "source_ids" not in steps["score_daily_event_candidates"]
    assert steps["score_daily_event_candidates"]["max_age_days"] == 21
    assert "source_ids" not in steps["assign_daily_topics"]
    opportunity_sequence = [
        "expand_daily_opportunity_events",
        "schedule_daily_opportunity_resolution",
        "execute_daily_opportunity_resolution",
        "ground_resolved_opportunity_sources",
        "refresh_daily_opportunity_events",
        "audit_daily_opportunity_events",
        "build_daily_event_candidates",
    ]
    step_ids = [step["id"] for step in contract["steps"]]
    assert [step_ids.index(step_id) for step_id in opportunity_sequence] == sorted(
        step_ids.index(step_id) for step_id in opportunity_sequence
    )
    assert steps["schedule_daily_opportunity_resolution"]["generated_by"] == (
        "opportunity_events.expand"
    )
    assert steps["execute_daily_opportunity_resolution"]["generated_by"] == (
        "opportunity_events.expand"
    )
    assert steps["execute_daily_opportunity_resolution"]["max_rounds"] >= 2
    assert steps["audit_daily_opportunity_events"]["type"] == (
        "opportunity_events.quality_gate"
    )
    assert steps["audit_daily_opportunity_events"]["min_verified_events"] == 1
    early_report_index = step_ids.index("generate_initial_daily_headline_edition")
    assert step_ids.index("assign_daily_topics") < early_report_index
    assert early_report_index < step_ids.index("mine_initial_research_expansion")
    assert steps["generate_initial_daily_headline_edition"]["product_ids"] == [
        "ai_daily_brief_obsidian_private",
        "ai_daily_brief_en",
    ]
    assert steps["mine_initial_research_expansion"]["top_clusters"] == 3
    assert steps["mine_initial_research_invention"]["top_clusters"] == 3
    assert steps["run_pre_experiment_analysis"]["top_clusters"] == 3
    assert steps["run_pre_experiment_analysis"]["analysis_phase"] == "pre_experiment"
    assert steps["compile_topic_bound_experiment_requests"]["topic_ids_from_analysis_run"] is True
    assert steps["run_topic_bound_experiment_lifecycle"]["topic_ids_from_analysis_run"] is True
    assert steps["execute_topic_research_actions"]["topic_limit"] == 3
    assert steps["run_post_experiment_analysis"]["top_clusters"] == 3
    assert steps["run_post_experiment_analysis"]["analysis_phase"] == "post_experiment"
    assert step_ids.index("generate_daily_reader_family") > step_ids.index(
        "run_post_experiment_analysis"
    )

    step_types = [step["type"] for step in contract["steps"]]
    assert "report.generate" in step_types
    assert "studyos.export" in step_types
    assert "studyos.export_dossiers" in step_types
    assert "zotero.export_dossier_papers" in step_types
    assert all("canary" not in step["id"] for step in contract["steps"])
