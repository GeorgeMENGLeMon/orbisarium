from __future__ import annotations

from getinfo.utils import load_data


def test_discovery_policy_contains_required_loops_and_targets() -> None:
    policy = load_data("config/discovery-policy.yaml")

    assert "rapid_scan" in policy["cadence"]
    assert "hot_sources" in policy["cadence"]
    assert "four_hour_discovery" in policy["cadence"]
    assert "daily_brief" in policy["cadence"]
    assert "weekly_graph_curator" in policy["cadence"]

    target_ids = {target["id"] for target in policy["discovery_targets"]}
    assert "frontier_ai_labs" in target_ids
    assert "top_university_ai_labs" in target_ids
    assert "paper_and_code_ecosystem" in target_ids
    assert "researcher_graph" in target_ids
    assert "developer_platforms_and_events" in target_ids
    assert "engineering_communities" in target_ids
    assert "chinese_knowledge_communities" in target_ids

    rules = {rule["trigger"] for rule in policy["follow_the_thread_rules"]}
    assert "high_quality_blog_post" in rules
    assert "high_quality_paper" in rules
    assert "high_quality_github_repo" in rules
    assert "high_quality_x_thread_or_quote" in rules
    assert "high_quality_forum_discussion" in rules
    assert "relevant_developer_event_or_changelog" in rules
