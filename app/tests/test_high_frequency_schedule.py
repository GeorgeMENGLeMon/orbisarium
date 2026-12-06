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


def test_rapid_scan_contract_is_deterministic_and_codex_free() -> None:
    contract = load_data("contracts/rapid-scan.yaml")

    assert contract["preflight"]["require_codex_auth"] is False
    assert all(step["type"] != "codex.exec" for step in contract["steps"])
    assert any(step["id"] == "scan_p0_p1_people_timelines" for step in contract["steps"])


def test_discovery_policy_has_fast_radar_and_medium_discovery() -> None:
    policy = load_data("config/discovery-policy.yaml")

    assert policy["cadence"]["rapid_scan"]["frequency"] == "15m"
    assert policy["cadence"]["hot_sources"]["frequency"] == "10m-30m"
    assert policy["cadence"]["four_hour_discovery"]["frequency"] == "4h"
