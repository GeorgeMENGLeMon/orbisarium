from __future__ import annotations

from pathlib import Path

from getinfo.utils import load_data


def _step_types(path: str) -> list[str]:
    contract = load_data(Path(path))
    return [str(step.get("type")) for step in contract.get("steps", [])]


def test_daily_heavy_contract_promotes_analysis_ready_signals_before_report_generation() -> None:
    types = _step_types("contracts/daily-heavy-intelligence.yaml")

    assert "signal.promote_analysis_ready" in types
    assert "report.generate" in types
    assert types.index("daily_heavy.analyze") < types.index("signal.promote_analysis_ready")
    assert types.index("signal.promote_analysis_ready") < types.index("report.generate")


def test_daily_heavy_contract_consumes_record_specific_exploration_before_promotion() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    ids = [str(step.get("id")) for step in contract.get("steps", [])]
    steps = {str(step.get("id")): step for step in contract.get("steps", [])}

    ordered = [
        "run_daily_heavy_analysis",
        "schedule_record_specific_exploration",
        "execute_record_specific_exploration",
        "ground_record_specific_exploration_documents",
        "refresh_topics_after_record_specific_exploration",
        "refresh_research_invention_after_record_specific_exploration",
        "rerun_daily_heavy_analysis_after_record_specific_exploration",
        "promote_analysis_ready_signals",
        "generate_report_family",
    ]
    assert all(step_id in ids for step_id in ordered)
    assert [ids.index(step_id) for step_id in ordered] == sorted(ids.index(step_id) for step_id in ordered)
    assert steps["schedule_record_specific_exploration"]["generated_by"] == "daily_heavy_record_insight"
    assert steps["execute_record_specific_exploration"]["generated_by"] == "daily_heavy_record_insight"
    assert steps["schedule_record_specific_exploration"]["current_run_only"] is True
    assert steps["execute_record_specific_exploration"]["current_run_only"] is True
    assert steps["schedule_record_specific_exploration"]["fair_by_topic"] is True
    assert steps["execute_record_specific_exploration"]["limit"] == 3
    assert steps["execute_record_specific_exploration"]["max_wall_seconds"] >= 600
    assert steps["execute_record_specific_exploration"]["require_queued"] is True
    assert steps["execute_record_specific_exploration"]["max_rounds"] >= 2
    assert steps["rerun_daily_heavy_analysis_after_record_specific_exploration"]["type"] == "daily_heavy.analyze"


def test_daily_heavy_contract_consumes_quality_gap_exploration_before_promotion() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    ids = [str(step.get("id")) for step in contract.get("steps", [])]
    steps = {str(step.get("id")): step for step in contract.get("steps", [])}

    ordered = [
        "rerun_daily_heavy_analysis_after_record_specific_exploration",
        "schedule_quality_gap_exploration",
        "execute_quality_gap_exploration",
        "ground_quality_gap_exploration_documents",
        "refresh_topics_after_quality_gap_exploration",
        "refresh_research_invention_after_quality_gap_exploration",
        "rerun_daily_heavy_analysis_after_quality_gap_exploration",
        "promote_analysis_ready_signals",
        "generate_report_family",
    ]

    assert all(step_id in ids for step_id in ordered)
    assert [ids.index(step_id) for step_id in ordered] == sorted(ids.index(step_id) for step_id in ordered)
    assert steps["schedule_quality_gap_exploration"]["generated_by"] == "daily_heavy_quality_gap"
    assert steps["execute_quality_gap_exploration"]["generated_by"] == "daily_heavy_quality_gap"
    assert steps["schedule_quality_gap_exploration"]["current_run_only"] is True
    assert steps["execute_quality_gap_exploration"]["current_run_only"] is True
    assert steps["schedule_quality_gap_exploration"]["fair_by_topic"] is True
    assert steps["execute_quality_gap_exploration"]["limit"] == 3
    assert steps["execute_quality_gap_exploration"]["max_wall_seconds"] >= 600
    assert steps["execute_quality_gap_exploration"]["require_queued"] is True
    assert steps["execute_quality_gap_exploration"]["max_rounds"] >= 2
    assert steps["rerun_daily_heavy_analysis_after_quality_gap_exploration"]["type"] == "daily_heavy.analyze"


def test_daily_heavy_contract_runs_report_gate_repair_loop_before_studyos_export() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    ids = [str(step.get("id")) for step in contract.get("steps", [])]
    steps = {str(step.get("id")): step for step in contract.get("steps", [])}

    ordered = [
        "generate_report_family",
        "schedule_report_gate_record_repairs",
        "execute_report_gate_record_repairs",
        "schedule_report_gate_quality_repairs",
        "execute_report_gate_quality_repairs",
        "ground_report_gate_repair_documents",
        "refresh_topics_after_report_gate_repairs",
        "refresh_research_invention_after_report_gate_repairs",
        "execute_research_actions_after_report_gate_repairs",
        "execute_research_action_exploration_after_report_gate_repairs",
        "ground_research_action_evidence_after_report_gate_repairs",
        "refresh_topics_after_research_actions_after_report_gate_repairs",
        "refresh_research_invention_after_research_actions_after_report_gate_repairs",
        "compile_post_repair_experiment_requests",
        "run_post_repair_experiment_lifecycle",
        "rerun_daily_heavy_analysis_after_report_gate_repairs",
        "promote_analysis_ready_signals_after_report_gate_repairs",
        "regenerate_report_family_after_report_gate_repairs",
        "export_reports_to_studyos_draft_queue",
    ]

    assert all(step_id in ids for step_id in ordered)
    assert [ids.index(step_id) for step_id in ordered] == sorted(ids.index(step_id) for step_id in ordered)
    assert steps["schedule_report_gate_record_repairs"]["generated_by"] == "daily_heavy_record_insight"
    assert steps["execute_report_gate_record_repairs"]["generated_by"] == "daily_heavy_record_insight"
    assert steps["schedule_report_gate_record_repairs"]["current_run_only"] is True
    assert steps["execute_report_gate_record_repairs"]["current_run_only"] is True
    assert steps["schedule_report_gate_record_repairs"]["fair_by_topic"] is True
    assert steps["schedule_report_gate_quality_repairs"]["generated_by"] == "report-promotion-gate-v1"
    assert steps["execute_report_gate_quality_repairs"]["generated_by"] == "report-promotion-gate-v1"
    assert steps["schedule_report_gate_quality_repairs"]["current_run_only"] is True
    assert steps["execute_report_gate_quality_repairs"]["current_run_only"] is True
    assert steps["schedule_report_gate_quality_repairs"]["fair_by_topic"] is True
    assert steps["execute_report_gate_record_repairs"]["require_queued"] is True
    assert steps["execute_report_gate_quality_repairs"]["require_queued"] is True
    assert steps["execute_research_actions_after_report_gate_repairs"]["type"] == "research_actions.execute"
    assert steps["execute_research_actions_after_report_gate_repairs"]["topic_ids_from_analysis_run"] is True
    assert steps["compile_post_repair_experiment_requests"]["topic_ids_from_analysis_run"] is True
    assert steps["run_post_repair_experiment_lifecycle"]["topic_ids_from_analysis_run"] is True
    assert steps["promote_analysis_ready_signals_after_report_gate_repairs"]["type"] == "signal.promote_analysis_ready"
    assert steps["regenerate_report_family_after_report_gate_repairs"]["type"] == "report.generate"


def test_daily_heavy_contract_refreshes_analysis_after_experiment_decisions() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    ids = [str(step.get("id")) for step in contract.get("steps", [])]
    steps = {str(step.get("id")): step for step in contract.get("steps", [])}

    ordered = [
        "compile_snapshot_bound_experiment_requests",
        "run_snapshot_bound_experiment_lifecycle",
        "refresh_analysis_after_experiment_decisions",
        "mine_skill_candidates",
        "generate_report_family",
    ]
    assert all(step_id in ids for step_id in ordered)
    assert [ids.index(step_id) for step_id in ordered] == sorted(
        ids.index(step_id) for step_id in ordered
    )
    assert (
        steps["compile_snapshot_bound_experiment_requests"]["type"]
        == "experiment.compile"
    )
    assert (
        steps["run_snapshot_bound_experiment_lifecycle"]["type"]
        == "experiment.lifecycle"
    )
    assert steps["refresh_analysis_after_experiment_decisions"]["type"] == "daily_heavy.analyze"
    assert steps["refresh_analysis_after_experiment_decisions"]["ai_mode"] == "dynamic"


def test_daily_heavy_contract_declares_pre_and_post_experiment_analysis_phases() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    steps = {str(step.get("id")): step for step in contract.get("steps", [])}

    for step_id in (
        "run_daily_heavy_analysis",
        "rerun_daily_heavy_analysis_after_record_specific_exploration",
        "rerun_daily_heavy_analysis_after_quality_gap_exploration",
    ):
        assert steps[step_id]["analysis_phase"] == "pre_experiment"

    for step_id in (
        "refresh_analysis_after_experiment_decisions",
        "rerun_daily_heavy_analysis_after_report_gate_repairs",
    ):
        assert steps[step_id]["analysis_phase"] == "post_experiment"


def test_daily_heavy_contract_bounds_expensive_analysis_to_daily_top_three() -> None:
    contract = load_data(Path("contracts/daily-heavy-intelligence.yaml"))
    expensive_types = {"research_expansion.mine", "research_invention.mine", "daily_heavy.analyze"}
    expensive_steps = [
        step
        for step in contract.get("steps", [])
        if str(step.get("type")) in expensive_types
    ]

    assert expensive_steps
    assert all(int(step.get("top_clusters", 0)) == 3 for step in expensive_steps)


def test_research_institute_cycle_promotes_analysis_ready_signals_before_experiments() -> None:
    types = _step_types("contracts/research-institute-cycle.yaml")

    assert "signal.promote_analysis_ready" in types
    assert "experiment.compile" in types
    assert types.index("research_blackboard.schedule") < types.index("signal.promote_analysis_ready")
    assert types.index("signal.promote_analysis_ready") < types.index("experiment.compile")
