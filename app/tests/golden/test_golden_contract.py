from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_golden_expert_corpus_smoke_contract_is_bounded_and_hard_gated() -> None:
    contract = json.loads(
        (ROOT / "contracts" / "golden-expert-corpus-smoke.yaml").read_text(
            encoding="utf-8"
        )
    )
    steps = contract["steps"]

    assert [step["type"] for step in steps] == [
        "expert_corpus.activate",
        "expert_corpus.hydrate_registered",
        "expert_corpus.audit",
    ]
    assert steps[1]["current_run_only"] is True
    assert "ai_mode" not in steps[1]
    assert steps[2]["required_result_statuses"] == ["pass"]
    assert steps[0]["lens_ids"] == steps[2]["lens_ids"]


def test_golden_autoresearch_contract_syncs_before_investigation_and_before_finalizer() -> None:
    contract = json.loads(
        (ROOT / "contracts" / "golden-autoresearch-dossier.yaml").read_text(
            encoding="utf-8"
        )
    )
    steps = contract["steps"]
    step_types = [step["type"] for step in steps]
    runtime_projection = contract["runtime_state"]["import_projection"]
    assert runtime_projection["mode"] == "projected"
    assert runtime_projection["topic_ids"] == ["topic_kernel_design_autoresearch"]
    assert set(runtime_projection["source_ids"]) == {
        "source_manual_clipper_zhihu",
        "src_kda_github",
        "src_kernelwiki_github",
        "src_flashinfer_contest",
        "src_flashinfer_bench_docs",
        "src_flashinfer_bench_github",
        "src_flashinfer_bench_paper",
        "src_flashinfer_paper",
    }
    assert runtime_projection["lens_ids"] == [
        "minimal_builder_systems_lens",
        "representation_ablation_lens",
        "agent_trajectory_react_lens",
    ]
    sync_indexes = [
        index for index, step_type in enumerate(step_types) if step_type == "dossier.sync_topic"
    ]
    exploration_index = next(
        index
        for index, step in enumerate(steps)
        if step["id"] == "execute_autoresearch_investigation"
    )
    scheduler_index = step_types.index("exploration.schedule")
    finalizer_index = step_types.index("golden_dossier.finalize")
    experiment_decision_index = next(
        index
        for index, step in enumerate(steps)
        if step["id"] == "decide_autoresearch_experiments"
    )
    final_analysis_index = next(
        index
        for index, step in enumerate(steps)
        if step["id"] == "refresh_autoresearch_analysis_after_actions_and_experiments"
    )
    expert_analysis_index = step_types.index("daily_heavy.analyze")

    assert len(sync_indexes) == 3
    assert sync_indexes[0] < exploration_index
    post_investigation_sync_index = next(
        index
        for index, step in enumerate(steps)
        if step["id"] == "sync_autoresearch_dossier_after_investigation"
    )
    expansion_index = next(
        index
        for index, step in enumerate(steps)
        if step["id"] == "mine_autoresearch_expansion"
    )
    assert exploration_index < post_investigation_sync_index < expansion_index
    assert experiment_decision_index < final_analysis_index < sync_indexes[2] < finalizer_index
    focus_topic_id = "topic_kernel_design_autoresearch"
    assert steps[sync_indexes[0]]["topic_id"] == focus_topic_id
    assert steps[sync_indexes[1]]["topic_id"] == focus_topic_id
    assert steps[sync_indexes[2]]["topic_id"] == focus_topic_id
    assert all(
        steps[index]["golden_case_id"] == "kernel_design_autoresearch"
        for index in sync_indexes
    )
    assert steps[finalizer_index]["dossier_topic_id"] == focus_topic_id
    assert steps[final_analysis_index]["topic_ids"] == [focus_topic_id]
    assert steps[expert_analysis_index]["analysis_phase"] == "pre_experiment"
    assert steps[final_analysis_index]["analysis_phase"] == "post_experiment"
    assert steps[final_analysis_index]["required_result_statuses"] == ["pass"]
    assert steps[final_analysis_index]["required_result_minimums"] == {
        "analysis_artifact_count": 1,
        "expert_lens_depth_pass_count": 1,
    }
    assert steps[scheduler_index]["topic_ids"] == [focus_topic_id]
    assert steps[scheduler_index]["current_run_only"] is True
    assert "generated_by" not in steps[scheduler_index]
    assert steps[exploration_index]["topic_ids"] == [focus_topic_id]
    assert steps[exploration_index]["current_run_only"] is True
    assert steps[exploration_index]["max_wall_seconds"] >= 900
    assert {"research_expansion.mine", "research_invention.mine", "daily_heavy.analyze"}.issubset(
        step_types
    )
    assert {"experiment.compile", "experiment.execute", "experiment.decide"}.issubset(
        step_types
    )
    expert_activation_index = step_types.index("expert_corpus.activate")
    expert_backfill_index = next(
        index
        for index, step in enumerate(steps)
        if step["type"] == "expert_corpus.hydrate_registered"
    )
    expert_audit_index = step_types.index("expert_corpus.audit")
    assert (
        expert_activation_index
        < expert_backfill_index
        < expert_audit_index
        < expert_analysis_index
    )
    assert expert_audit_index < min(
        index
        for index, step_type in enumerate(step_types)
        if step_type in {"research_expansion.mine", "research_invention.mine", "daily_heavy.analyze"}
    )
    assert steps[expert_backfill_index]["current_run_only"] is True
    assert steps[expert_audit_index]["required_result_statuses"] == ["pass"]
    assert steps[expert_audit_index]["lens_ids"] == [
        "minimal_builder_systems_lens",
        "representation_ablation_lens",
        "agent_trajectory_react_lens",
    ]
    assert steps[expert_activation_index]["lens_ids"] == [
        "minimal_builder_systems_lens",
        "representation_ablation_lens",
        "agent_trajectory_react_lens",
    ]
    target_analysis_steps = [
        step
        for step in steps
        if step["type"]
        in {"research_expansion.mine", "research_invention.mine", "daily_heavy.analyze"}
    ]
    assert target_analysis_steps
    assert all(step["top_clusters"] == 1 for step in target_analysis_steps)
    assert all(step["topic_ids"] == [focus_topic_id] for step in target_analysis_steps)

    candidate_step = next(step for step in steps if step["type"] == "candidate_queue.build")
    ranker_step = next(step for step in steps if step["type"] == "ranker.score")
    topic_steps = [step for step in steps if step["type"] == "topic.assign_backfill"]
    topic_step = topic_steps[0]
    expected_source_ids = {
        "source_manual_clipper_zhihu",
        "src_kda_github",
        "src_kernelwiki_github",
        "src_flashinfer_contest",
        "src_flashinfer_bench_docs",
        "src_flashinfer_bench_github",
        "src_flashinfer_bench_paper",
        "src_flashinfer_paper",
    }
    assert set(candidate_step["source_ids"]) == expected_source_ids
    assert set(ranker_step["source_ids"]) == expected_source_ids
    assert set(topic_step["source_ids"]) == expected_source_ids
    assert topic_step["focus_topic_ids"] == [focus_topic_id]
    assert len(topic_steps) == 2
    assert all(step["focus_topic_ids"] == [focus_topic_id] for step in topic_steps)

    expansion_steps = [step for step in steps if step["type"] == "research_expansion.mine"]
    assert expansion_steps[0]["lane_ids"] == [
        "contextual_excavation_gate_agent",
        "exploration_planner_agent",
        "deep_loop_critique_agent",
    ]
    assert expansion_steps[1]["lane_ids"] == [
        "lab_strategy_agent",
        "paper_lineage_agent",
        "reproduction_planner_agent",
        "insight_mining_agent",
        "deep_loop_synthesis_agent",
    ]

    coverage_step = next(
        step for step in steps if step["type"] == "collector.source_coverage"
    )
    assert coverage_step["source_ids"] == [
        "src_kda_github",
        "src_kernelwiki_github",
        "src_flashinfer_contest",
        "src_flashinfer_bench_docs",
        "src_flashinfer_bench_github",
        "src_flashinfer_bench_paper",
        "src_flashinfer_paper",
    ]

    universe_step = next(step for step in steps if step["type"] == "source_universe.plan")
    assert universe_step["domain_ids"] == ["domain_kernel_autoresearch"]
    assert universe_step["family_ids"] == [
        "kernel_autoresearch_primary_implementation",
        "kernel_autoresearch_official_benchmark",
        "kernel_autoresearch_paper_lineage",
    ]

    paper_step = next(step for step in steps if step["type"] == "collector.papers")
    assert paper_step["source_ids"] == [
        "src_flashinfer_bench_paper",
        "src_flashinfer_paper",
    ]

    required_minimums = {
        "research_invention.mine": {
            "fully_accepted_topic_count": 1,
            "research_idea_count": 1,
            "experiment_blueprint_count": 1,
        },
        "daily_heavy.analyze": {
            "analysis_artifact_count": 1,
            "expert_lens_depth_pass_count": 1,
        },
        "research_actions.execute": {
            "completed_action_count": 1,
            "new_artifact_count": 1,
        },
        "experiment.compile": {
            "experiment_count": 1,
            "ready_count": 1,
            "benchmark_experiment_count": 1,
        },
        "experiment.execute": {"executed_count": 1},
        "experiment.decide": {"decision_count": 1},
    }
    for step_type, minimums in required_minimums.items():
        step = next(item for item in steps if item["type"] == step_type)
        assert step["required_result_minimums"] == minimums
        assert step["required_result_statuses"]


def test_source_universe_defines_three_independent_kernel_autoresearch_families() -> None:
    universe = json.loads(
        (ROOT / "config" / "source-universe.yaml").read_text(encoding="utf-8")
    )
    domain = next(
        item
        for item in universe["domains"]
        if item["id"] == "domain_kernel_autoresearch"
    )
    families = {item["id"]: item for item in domain["families"]}

    assert set(families) == {
        "kernel_autoresearch_primary_implementation",
        "kernel_autoresearch_official_benchmark",
        "kernel_autoresearch_paper_lineage",
    }
    assert {
        source["id"]
        for source in families["kernel_autoresearch_primary_implementation"]["seed_sources"]
    } == {"src_kda_github", "src_kernelwiki_github"}
    assert {
        source["id"]
        for source in families["kernel_autoresearch_official_benchmark"]["seed_sources"]
    } == {
        "src_flashinfer_contest",
        "src_flashinfer_bench_docs",
        "src_flashinfer_bench_github",
    }
    assert {
        source["id"]
        for source in families["kernel_autoresearch_paper_lineage"]["seed_sources"]
    } == {"src_flashinfer_bench_paper", "src_flashinfer_paper"}
