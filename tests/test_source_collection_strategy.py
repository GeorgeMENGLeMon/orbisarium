from __future__ import annotations

from getinfo.utils import load_data


def test_source_collection_strategy_has_expected_runtime_and_groups() -> None:
    strategy = load_data("config/source-collection-strategy.yaml")

    runtime = strategy["runtime_modes"]["logged_in_fulltext"]
    assert runtime["preferred"] == "dedicated_playwright_profile"
    assert "manual_login_only" in runtime["guardrails"]
    assert runtime["local_mac"]["foreground_policy"] == (
        "must_not_use_daily_foreground_browser_for_scheduled_jobs"
    )

    cadence = strategy["cadence"]
    assert cadence["rapid_scan"]["frequency"] == "15m"
    assert cadence["zhihu_discovery"]["fulltext_policy"] == "only_top_ranked_or_user_requested"

    groups = strategy["source_groups"]
    assert "frontier_ai_labs" in groups
    assert "developer_events" in groups
    assert "forums" in groups
    assert "zhihu" in groups

    assert "Google Cloud" in groups["developer_events"]["targets"]
    assert "Hacker News" in groups["forums"]["targets"]
    assert "logged_in_browser_fulltext_top_k" in groups["zhihu"]["source_modes"]


def test_source_collection_strategy_has_query_packs_and_promotion_rules() -> None:
    strategy = load_data("config/source-collection-strategy.yaml")

    query_packs = strategy["query_packs"]
    assert "research" in query_packs
    assert "developer_opportunity" in query_packs
    assert "chinese_community" in query_packs

    promotion = strategy["promotion_rules"]
    assert promotion["zhihu_fulltext"]["api_summary_fallback_status"] == "api_text_snapshot"
    assert "official_event_page" in promotion["developer_event"]["accept_requires"]
