from __future__ import annotations

from getinfo.intelligence.role_model_experiment import (
    DEFAULT_MODEL_SPECS,
    DEFAULT_ROLES,
    FOLLOWUP_ROUNDS,
    build_round_task,
    compact_source_pack,
)


def test_default_roles_are_configured_research_lenses() -> None:
    role_ids = {role["id"] for role in DEFAULT_ROLES}

    assert "minimal_builder_systems_lens" in role_ids
    assert "world_model_causal_lens" in role_ids
    assert "representation_ablation_lens" in role_ids
    assert "agent_trajectory_react_lens" in role_ids
    assert all(role.get("lens_profile") for role in DEFAULT_ROLES)


def test_model_specs_cover_gemini_and_cpa_comparison_targets() -> None:
    agent_ids = {spec["agent_id"] for spec in DEFAULT_MODEL_SPECS}

    assert "role_experiment_gemini_31_pro" in agent_ids
    assert "role_experiment_gemini_35_flash" in agent_ids
    assert "role_experiment_gemini_35_pro" in agent_ids
    assert "role_experiment_cpa_gpt54_high" in agent_ids
    assert "role_experiment_cpa_gpt55_high" in agent_ids


def test_round_task_has_initial_plus_three_followups() -> None:
    source_pack = {
        "title": "Every Agentic Engineering Hack I Know",
        "source_url": "https://x.com/mvanhorn/status/2061877533885473181",
        "evidence_summary": "Agentic engineering article about plans and workflows.",
        "source_links": ["https://x.com/mvanhorn/status/2061877533885473181"],
        "short_excerpts": ["The article argues plan.md is a persistent checkpoint."],
    }
    role = next(role for role in DEFAULT_ROLES if role["id"] == "agent_trajectory_react_lens")

    tasks = [
        build_round_task(source_pack=source_pack, role=role, round_index=index, prior_answers=[])
        for index in range(len(FOLLOWUP_ROUNDS))
    ]

    assert len(FOLLOWUP_ROUNDS) == 4
    assert "initial" in tasks[0].lower()
    assert "follow-up round 3" in tasks[3].lower()
    assert "Use a research lens inspired by verified public work" in tasks[0]
    assert "You are Shunyu" not in tasks[0]
    assert "Do not quote long copyrighted passages" in tasks[0]


def test_compact_source_pack_limits_external_excerpts() -> None:
    pack = compact_source_pack(
        {
            "title": "Long external article",
            "source_url": "https://example.com/article",
            "raw_texts": [{"source": "mirror", "text": "a" * 5000}],
            "source_links": ["https://example.com/article"],
        },
        max_excerpt_chars=120,
    )

    assert pack["short_excerpts"][0]["text"] == "a" * 120
    assert pack["short_excerpts"][0]["truncated"] is True
