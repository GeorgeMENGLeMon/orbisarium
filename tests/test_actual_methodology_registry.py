from __future__ import annotations

from getinfo.utils import load_data


REQUIRED_ENTRIES = {
    "karpathy_autoresearch",
    "sutton_bitter_lesson",
    "silver_reward_is_enough",
    "chollet_measure_intelligence_arc",
    "shunyu_yao_react_tot",
    "khattab_dspy",
    "stanley_clune_open_endedness",
    "sakana_ai_scientist",
    "agent_laboratory",
    "voyager_skill_library",
    "eureka_reward_design",
    "funsearch_program_search",
    "alphaevolve_algorithm_discovery",
    "andrew_ng_data_centric_ai",
    "openai_harness_engineering",
    "anthropic_agent_context_engineering",
}


def test_actual_research_methodology_registry_is_agent_readable() -> None:
    registry = load_data("config/actual-research-methodology-registry.yaml")
    entries = registry["entries"]
    by_id = {entry["id"]: entry for entry in entries}

    assert registry["source_access_policy"]["do_not_treat_persona_as_methodology"] is True
    assert REQUIRED_ENTRIES.issubset(by_id)

    for entry in entries:
        assert entry["actual_role"].strip()
        assert entry["primary_methodology"].strip()
        assert len(entry["primary_sources"]) >= 1
        assert len(entry["core_loop"]) >= 3
        assert entry["evaluation_metric"].strip()
        assert len(entry["transfer_to_getinformation"]) >= 1
        assert len(entry["implementation_tasks"]) >= 1
        for source in entry["primary_sources"]:
            assert source["url"].startswith("https://")
            assert source["source_type"].strip()


def test_karpathy_entry_uses_actual_role_not_generic_researcher_label() -> None:
    registry = load_data("config/actual-research-methodology-registry.yaml")
    karpathy = next(entry for entry in registry["entries"] if entry["id"] == "karpathy_autoresearch")

    assert "researcher-engineer" in karpathy["actual_role"]
    assert "research-systems builder" in karpathy["actual_role"]
    assert karpathy["primary_methodology"] == "Minimal executable autoresearch loop"
