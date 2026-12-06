from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.pipeline.preflight import PreflightError, _check_model_route, run_preflight
from getinfo.harness.capabilities import ModelResponse
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.traces import ProviderHealthReceiptStore
from getinfo.utils import load_data


def test_preflight_blocks_contract_when_storage_guard_fails(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_storage_guard": True,
        }
    }

    with pytest.raises(PreflightError, match="storage.block_disk_count"):
        run_preflight(
            contract,
            project_root=tmp_path,
            env={"GETINFO_HOME": str(tmp_path / "runtime")},
            storage_guard_fn=lambda home, **kwargs: {
                "status": "fail",
                "checks": [
                    {
                        "id": "storage.block_disk_count",
                        "status": "fail",
                        "reason": "host exposes 2 block disks; policy allows 1",
                    }
                ],
            },
            path_size_fn=lambda home: {},
        )


def test_preflight_records_storage_guard_pass(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_storage_guard": True,
        }
    }

    checks = run_preflight(
        contract,
        project_root=tmp_path,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        storage_guard_fn=lambda home, **kwargs: {
            "status": "pass",
            "checks": [{"id": "storage.capacity", "status": "pass"}],
        },
        path_size_fn=lambda home: {"artifacts": 1},
    )

    assert checks[-1] == {
        "check": "storage_guard",
        "status": "pass",
        "details": [{"id": "storage.capacity", "status": "pass"}],
    }


def test_preflight_blocks_when_required_model_binding_is_not_live(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_model_routes": [
                {
                    "agent_id": "paper_research_agent",
                    "provider": "cpa_chatgpt",
                    "capability_route": "basic_json",
                }
            ],
        }
    }

    with pytest.raises(PreflightError, match="paper_research_agent.*provider_unavailable"):
        run_preflight(
            contract,
            project_root=tmp_path,
            model_route_check_fn=lambda **kwargs: {
                "status": "blocked",
                "agent_id": kwargs["requirement"]["agent_id"],
                "blockers": ["provider_unavailable"],
            },
        )


def test_preflight_records_each_live_model_binding(tmp_path: Path) -> None:
    requirements = [
        {"agent_id": "source_coverage_agent", "provider": "cpa_chatgpt"},
        {"agent_id": "paper_research_agent", "provider": "cpa_chatgpt"},
        {"agent_id": "agent_output_quality_critic", "provider": "cpa_chatgpt"},
    ]
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_model_routes": requirements,
        }
    }

    checks = run_preflight(
        contract,
        project_root=tmp_path,
        model_route_check_fn=lambda **kwargs: {
            "status": "pass",
            "agent_id": kwargs["requirement"]["agent_id"],
            "provider": "cpa_chatgpt",
            "model": "gpt-5.6-sol",
        },
    )

    assert checks[-1]["check"] == "model_routes"
    assert checks[-1]["status"] == "pass"
    assert [item["agent_id"] for item in checks[-1]["details"]] == [
        item["agent_id"] for item in requirements
    ]


def _write_half_open_model_config(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True)
    config_path = config_dir / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "capability_routes": {
                    "basic_json": {
                        "minimum_reasoning_tier": "high",
                        "requires_structured_output": True,
                    }
                },
                "model_drivers": {
                    "cpa": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-frontier",
                        "reasoning_tier": "xhigh",
                        "reasoning_effort": "high",
                        "context_tokens": 200000,
                    }
                },
                "agents": {
                    "paper_research_agent": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-frontier",
                        "reasoning_effort": "high",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    health_path = tmp_path / "runtime" / "model-provider-health.json"
    env = {
        "CPA_API_KEY": "test-key",
        "CPA_BASE_URL": "https://cpa.example/v1",
        "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
        "GETINFO_MODEL_HEALTH_FILE": str(health_path),
        "GETINFO_PROVIDER_HALF_OPEN_COOLDOWN_SECONDS": "0",
    }
    registry = ModelRegistry.from_config(
        config_path,
        env=env,
        agent_id="paper_research_agent",
    )
    driver = registry.drivers[0]
    store = ProviderHealthReceiptStore(health_path, transient_failure_threshold=3)
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )
    for _ in range(3):
        store.record(
            ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-frontier",
                error_type="http_502",
            ),
            binding=driver.health_binding,
        )
    return config_path, env


def test_model_route_preflight_half_open_probe_recovers_transient_circuit(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, env = _write_half_open_model_config(tmp_path)
    probe_calls: list[str] = []

    def fake_smoke(*, registry, **kwargs):
        driver = registry.drivers[0]
        driver.record_health(
            ModelResponse(
                status="completed",
                provider="cpa_chatgpt",
                model="gpt-frontier",
                output={"status": "ok"},
            )
        )
        probe_calls.append(driver.capabilities().model)
        return {
            "status": "pass",
            "provider": "cpa_chatgpt",
            "model": "gpt-frontier",
        }

    monkeypatch.setattr("getinfo.pipeline.preflight.run_model_provider_smoke", fake_smoke)

    result = _check_model_route(
        root=tmp_path,
        source_env=env,
        requirement={
            "agent_id": "paper_research_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    )

    assert result["status"] == "pass"
    assert result["health"] == "available"
    assert result["half_open_probe"]["status"] == "pass"
    assert probe_calls == ["gpt-frontier"]


def test_model_route_preflight_bootstraps_missing_live_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, env = _write_half_open_model_config(tmp_path)
    Path(env["GETINFO_MODEL_HEALTH_FILE"]).unlink()
    probe_calls: list[str] = []

    def fake_smoke(*, registry, **kwargs):
        driver = registry.drivers[0]
        driver.record_health(
            ModelResponse(
                status="completed",
                provider="cpa_chatgpt",
                model="gpt-frontier",
                output={"status": "ok"},
            )
        )
        probe_calls.append(driver.capabilities().model)
        return {
            "status": "pass",
            "provider": "cpa_chatgpt",
            "model": "gpt-frontier",
        }

    monkeypatch.setattr("getinfo.pipeline.preflight.run_model_provider_smoke", fake_smoke)

    result = _check_model_route(
        root=tmp_path,
        source_env=env,
        requirement={
            "agent_id": "paper_research_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    )

    assert result["status"] == "pass"
    assert result["health"] == "available"
    assert result["half_open_probe"]["status"] == "pass"
    assert probe_calls == ["gpt-frontier"]


def test_model_route_preflight_respects_half_open_cooldown(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, env = _write_half_open_model_config(tmp_path)
    env["GETINFO_PROVIDER_HALF_OPEN_COOLDOWN_SECONDS"] = "600"
    monkeypatch.setattr(
        "getinfo.pipeline.preflight.run_model_provider_smoke",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("probe must wait for cooldown")),
    )

    result = _check_model_route(
        root=tmp_path,
        source_env=env,
        requirement={
            "agent_id": "paper_research_agent",
            "provider": "cpa_chatgpt",
            "capability_route": "basic_json",
        },
    )

    assert result["status"] == "blocked"
    assert result["half_open_probe"]["status"] == "cooldown"


def test_preflight_skips_live_model_binding_checks_in_dry_run(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_model_routes": [
                {"agent_id": "paper_research_agent", "provider": "cpa_chatgpt"}
            ],
        }
    }

    checks = run_preflight(
        contract,
        project_root=tmp_path,
        dry_run=True,
        model_route_check_fn=lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("dry-run must not perform live model route checks")
        ),
    )

    assert checks[-1] == {"check": "model_routes", "status": "skipped_dry_run"}


def test_preflight_blocks_governed_research_without_integrity_key(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_harness_integrity_key": True,
        }
    }

    with pytest.raises(PreflightError, match="GETINFO_HARNESS_INTEGRITY_KEY"):
        run_preflight(contract, project_root=tmp_path, env={})


def test_preflight_records_valid_harness_integrity_key(tmp_path: Path) -> None:
    contract = {
        "preflight": {
            "require_writable_artifacts": False,
            "require_harness_integrity_key": True,
        }
    }

    checks = run_preflight(
        contract,
        project_root=tmp_path,
        env={"GETINFO_HARNESS_INTEGRITY_KEY": "ab" * 32},
    )

    assert checks[-1] == {"check": "harness_integrity_key", "status": "pass"}


def test_heavy_contracts_require_storage_guard() -> None:
    root = Path(__file__).parents[1]
    contracts = (
        "daily-heavy-intelligence.yaml",
        "exploration-backlog.yaml",
        "experiment-workbench.yaml",
        "research-institute-cycle.yaml",
    )

    for name in contracts:
        contract = load_data(root / "contracts" / name)
        assert contract["preflight"]["require_storage_guard"] is True, name


def test_long_running_systemd_services_use_resumable_run_leases() -> None:
    root = Path(__file__).parents[1]
    services = (
        "getinfo-daily-heavy.service",
        "getinfo-exploration.service",
        "getinfo-experiments.service",
        "getinfo-research-institute.service",
    )

    for name in services:
        text = (root / "systemd" / name).read_text(encoding="utf-8")
        assert "--resume-key" in text, name
        assert "--max-resume-attempts" in text, name
        assert "Restart=on-failure" in text, name
        assert "SuccessExitStatus=75" in text, name


def test_governed_research_contracts_require_harness_integrity_key() -> None:
    root = Path(__file__).parents[1]
    contracts = (
        "daily-heavy-intelligence.yaml",
        "exploration-backlog.yaml",
        "research-institute-cycle.yaml",
        "golden-autoresearch-dossier.yaml",
    )

    for name in contracts:
        contract = load_data(root / "contracts" / name)
        assert contract["preflight"]["require_harness_integrity_key"] is True, name


def test_golden_contract_requires_live_high_xhigh_and_max_model_bindings() -> None:
    root = Path(__file__).parents[1]
    contract = load_data(root / "contracts" / "golden-autoresearch-dossier.yaml")

    assert [
        item["agent_id"]
        for item in contract["preflight"]["require_model_routes"]
    ] == [
        "source_coverage_agent",
        "paper_research_agent",
        "agent_output_quality_critic",
    ]
