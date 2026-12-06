from __future__ import annotations

from getinfo.collectors.source_coverage import DEFAULT_SOURCE_TYPES
from getinfo.utils import load_data


def test_opportunity_source_registry_covers_actionable_developer_and_student_sources() -> None:
    registry = load_data("config/sources-registry.yaml")
    sources = {source["id"]: source for source in registry["sources"]}
    required_ids = {
        "src_apple_swift_student_challenge",
        "src_github_student_pack",
        "src_github_student_developer_pack",
        "src_microsoft_for_startups",
        "src_google_developer_community",
        "src_google_developer_groups",
        "src_kaggle_competitions",
        "src_openai_developer_forum",
        "src_anthropic_events",
    }

    assert required_ids <= set(sources)
    for source_id in required_ids:
        source = sources[source_id]
        assert source["type"] in DEFAULT_SOURCE_TYPES
        assert source["status"] in {"candidate", "probation", "active"}
        assert source["collector"] in {"event_page", "docs_changelog_events"}
        assert source.get("url", "").startswith("https://")
        assert {"dev_opportunities", "student_opportunities", "learning_path", "tools_workflow"} & set(source["branch"])
        assert source.get("opportunity_focus")


def test_source_universe_opportunity_ids_are_runtime_collectable_when_promoted_to_registry() -> None:
    universe = load_data("config/source-universe.yaml")
    registry = load_data("config/sources-registry.yaml")
    registry_sources = {source["id"]: source for source in registry["sources"]}
    developer_domain = next(domain for domain in universe["domains"] if domain["id"] == "domain_developer_opportunities")
    universe_ids = {
        source["id"]
        for family in developer_domain["families"]
        for source in family.get("seed_sources", [])
        if source["id"]
        in {
            "src_apple_swift_student_challenge",
            "src_github_student_pack",
            "src_kaggle_competitions",
        }
    }

    assert universe_ids == {
        "src_apple_swift_student_challenge",
        "src_github_student_pack",
        "src_kaggle_competitions",
    }
    for source_id in universe_ids:
        assert registry_sources[source_id]["type"] in DEFAULT_SOURCE_TYPES
