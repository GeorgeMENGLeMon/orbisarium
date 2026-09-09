from __future__ import annotations

from getinfo.utils import load_data


def test_high_frequency_schedules_are_configured() -> None:
    schedules = {item["id"]: item for item in load_data("config/schedules.yaml")["schedules"]}

    assert schedules["rapid_scan"]["cadence"] == "15m"
    assert schedules["rapid_scan"]["contract"] == "contracts/rapid-scan.yaml"
    assert schedules["x_timeline"]["cadence"] == "15m"
    assert schedules["source_discovery"]["cadence"] == "4h"
    assert schedules["ai_provider_blocker_push"]["contract"] == "scripts/notify_provider_blocker.py"
    assert schedules["ai_provider_blocker_push"]["systemd_timer"] == "getinfo-provider-blocker-push.timer"
    assert schedules["source_registry_curator"]["contract"] == "contracts/source-registry-curator.yaml"
    assert schedules["source_registry_curator"]["systemd_timer"] == "getinfo-source-registry-curator.timer"
    assert schedules["source_registry_curator"]["cadence"] == "6h_safe_source_expansion_preview"


def test_rapid_scan_contract_triages_new_events_without_duplicate_source_collection() -> None:
    contract = load_data("contracts/rapid-scan.yaml")

    assert contract["preflight"]["require_codex_auth"] is False
    assert all(step["type"] != "codex.exec" for step in contract["steps"])
    duplicate_collectors = {
        "collector.x_sources",
        "collector.source_coverage",
        "collector.papers",
    }
    assert all(step["type"] not in duplicate_collectors for step in contract["steps"])
    assert any(step["type"] == "collector.market_data" for step in contract["steps"])
    assert any(step["type"] == "candidate_queue.build" for step in contract["steps"])
    assert any(step["type"] == "ranker.score" for step in contract["steps"])


def test_daily_collection_uses_versioned_entry_coverage_not_static_plan() -> None:
    contract = load_data("contracts/daily.yaml")

    assert all(step["type"] != "collector.official_plan" for step in contract["steps"])
    steps = {step["id"]: step for step in contract["steps"]}
    assert steps["plan_source_universe_coverage"]["type"] == "source_universe.plan"
    claim = steps["claim_due_daily_sources"]
    coverage = steps["collect_official_sources"]
    assert claim["type"] == "source_dispatch.claim_due"
    assert claim["max_sources"] == 18
    assert coverage["type"] == "collector.source_coverage"
    assert "jobs_page" in claim["source_types"]
    assert "research_seminar" in claim["source_types"]
    assert coverage["dispatch_from"] == "claim_due_daily_sources"
    assert steps["ground_daily_source_documents"]["type"] == "document_grounding.ensure"
    assert steps["build_daily_candidate_queue"]["candidate_types"] == ["event"]
    assert steps["score_daily_candidates"]["candidate_types"] == ["event"]


def test_heavy_and_source_discovery_contracts_do_not_repeat_static_homepage_scans() -> None:
    heavy = load_data("contracts/daily-heavy-intelligence.yaml")
    discovery = load_data("contracts/source-discovery.yaml")

    assert all(step["type"] != "collector.official_plan" for step in heavy["steps"])
    heavy_steps = {step["id"]: step for step in heavy["steps"]}
    claim = heavy_steps["claim_due_heavy_public_sources"]
    coverage = heavy_steps["scan_public_source_coverage"]
    assert "jobs_page" in claim["source_types"]
    assert "research_seminar" in claim["source_types"]
    assert claim["max_sources"] == 24
    assert coverage["dispatch_from"] == "claim_due_heavy_public_sources"
    assert heavy_steps["build_candidate_queue"]["candidate_types"] == ["event"]
    assert heavy_steps["score_candidates"]["candidate_types"] == ["event"]

    assert all(step["type"] != "collector.official_plan" for step in discovery["steps"])
    discovery_steps = {step["id"]: step for step in discovery["steps"]}
    assert discovery_steps["plan_source_universe_coverage"]["type"] == "source_universe.plan"


def test_discovery_policy_has_fast_radar_and_medium_discovery() -> None:
    policy = load_data("config/discovery-policy.yaml")

    assert policy["cadence"]["rapid_scan"]["frequency"] == "15m"
    assert policy["cadence"]["hot_sources"]["frequency"] == "10m-30m"
    assert policy["cadence"]["four_hour_discovery"]["frequency"] == "4h"
