from __future__ import annotations

from getinfo.intelligence.expert_lens import (
    build_expert_lens_task,
    build_research_invention_artifact,
    load_expert_lens_profiles,
    run_cross_lens_debate,
    select_relevant_lenses,
)
from getinfo.utils import load_data


def test_core_expert_lens_profiles_have_verified_source_channels() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    sources = {source["id"]: source for source in load_data("config/sources-registry.yaml")["sources"]}

    assert {profile["source_person_id"] for profile in profiles} >= {
        "person_andrej_karpathy",
        "person_yann_lecun",
        "person_kaiming_he",
        "person_shunyu_yao",
        "person_fei_fei_li",
        "person_richard_sutton",
        "person_francois_chollet",
        "person_lilian_weng",
    }
    assert len(profiles) == 8

    trusted_roles = {"official_profile", "personal_homepage", "personal_blog", "google_scholar", "official_lab_profile"}
    for profile in profiles:
        assert profile["status"] == "probation"
        assert "lens" in profile["id"]
        assert len(profile["evidence_ids"]) >= 3
        profile_sources = [sources[source_id] for source_id in profile["evidence_ids"]]
        assert all(source["parent_person_id"] == profile["source_person_id"] for source in profile_sources)
        assert any(source.get("source_role") in trusted_roles for source in profile_sources)
        assert profile["non_attribution_rule"]


def test_builder_and_ablation_lenses_include_item_level_primary_work() -> None:
    profiles = {
        profile["id"]: profile
        for profile in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    }
    sources = {
        source["id"]: source
        for source in load_data("config/sources-registry.yaml")["sources"]
    }

    builder_ids = set(profiles["minimal_builder_systems_lens"]["evidence_ids"])
    ablation_ids = set(profiles["representation_ablation_lens"]["evidence_ids"])
    assert {
        "src_karpathy_autoresearch",
        "src_karpathy_nanochat",
        "src_karpathy_build_nanogpt",
    } <= builder_ids
    assert {
        "src_kaiming_resnet_paper",
        "src_kaiming_moco_paper",
        "src_kaiming_mae_paper",
    } <= ablation_ids
    assert all(sources[source_id]["parent_person_id"] == "person_andrej_karpathy" for source_id in builder_ids)
    assert all(sources[source_id]["parent_person_id"] == "person_kaiming_he" for source_id in ablation_ids)


def test_golden_expert_lenses_have_item_level_method_source_diversity() -> None:
    profiles = {
        profile["id"]: profile
        for profile in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    }
    sources = {
        source["id"]: source
        for source in load_data("config/sources-registry.yaml")["sources"]
    }
    expected = {
        "minimal_builder_systems_lens": {
            "src_karpathy_recipe_nn",
            "src_karpathy_nano_gpt",
        },
        "representation_ablation_lens": {
            "src_kaiming_mae_repo",
            "src_kaiming_moco_repo",
        },
        "agent_trajectory_react_lens": {
            "src_react_repo",
            "src_tree_of_thoughts_repo",
        },
    }

    for lens_id, required_ids in expected.items():
        evidence_ids = set(profiles[lens_id]["evidence_ids"])
        assert required_ids <= evidence_ids
        method_sources = [
            sources[source_id]
            for source_id in evidence_ids
            if sources[source_id].get("operator_evidence_confidence") is not None
        ]
        assert {source["type"] for source in method_sources} >= {
            "github_repo",
        }
        if lens_id == "minimal_builder_systems_lens":
            assert "blog_post" in {source["type"] for source in method_sources}
        else:
            assert "paper_index" in {source["type"] for source in method_sources}


def test_expert_lens_prompt_uses_research_lens_not_persona() -> None:
    profile = next(
        profile
        for profile in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
        if profile["id"] == "world_model_causal_lens"
    )
    task = build_expert_lens_task(
        source_pack={
            "title": "World model signal",
            "source_url": "https://example.com/world-model",
            "evidence_summary": "A signal about predictive world models and planning.",
            "short_excerpts": [],
        },
        lens_profile=profile,
        prior_findings=[],
    )

    assert "Use a research lens inspired by verified public work" in task
    assert "Do not claim to be" in task
    assert "You are Yann" not in task
    assert "You are LeCun" not in task
    assert "world_model_causal_lens" in task
    assert "source_person_id" in task
    assert "cognitive_operator_contract" in task
    assert "cognitive_operator_output" in task


def test_select_relevant_lenses_returns_subset_for_agent_workflow_signal() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    selected = select_relevant_lenses(
        {
            "title": "ReAct agent workflow reliability",
            "topics": ["agents", "tool use", "trajectory", "workflow", "evals"],
            "summary": "A source argues that AI agents need shared context, search, reflection, and harness loops.",
        },
        profiles,
        min_count=3,
        max_count=6,
    )
    selected_ids = {profile["id"] for profile in selected}

    assert 3 <= len(selected) <= 6
    assert len(selected) < len(profiles)
    assert "agent_trajectory_react_lens" in selected_ids
    assert "minimal_builder_systems_lens" in selected_ids


def test_cross_lens_debate_and_synthesis_produce_combined_experiment() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")[:3]
    lens_outputs = [
        {
            "lens_id": profiles[0]["id"],
            "answer_markdown": "Build a minimal end-to-end loop first.",
            "research_hypotheses": ["A tiny loop with traceable evals beats a large unobserved agent."],
            "experiment_ideas": ["Implement a smoke-test harness with one collector and one critic."],
            "source_urls": ["https://example.com/a"],
        },
        {
            "lens_id": profiles[1]["id"],
            "answer_markdown": "Test whether the architecture learns predictive state rather than prompt tricks.",
            "research_hypotheses": ["World model state should improve transfer under environment changes."],
            "experiment_ideas": ["Ablate predictive state memory versus prompt-only memory."],
            "source_urls": ["https://example.com/b"],
        },
        {
            "lens_id": profiles[2]["id"],
            "answer_markdown": "Use ablations and benchmark slices to isolate representation quality.",
            "research_hypotheses": ["Representation bottlenecks explain most failures."],
            "experiment_ideas": ["Run an ablation grid over representations, memory, and evaluator feedback."],
            "source_urls": ["https://example.com/c"],
        },
    ]

    debate = run_cross_lens_debate(lens_outputs=lens_outputs, lens_profiles=profiles)
    artifact = build_research_invention_artifact(
        source_pack={"title": "Agentic workflow signal", "source_url": "https://example.com/signal"},
        lens_outputs=lens_outputs,
        debate=debate,
    )

    assert debate["consensus"]
    assert debate["disagreement"]
    assert debate["blind_spots"]
    assert debate["combined_experiments"]
    assert artifact["experiment_blueprints"]
    assert any(len(blueprint["source_lens_ids"]) >= 2 for blueprint in artifact["experiment_blueprints"])
    assert artifact["lens_trace"]["cross_lens_debate"]["combined_experiments"]
