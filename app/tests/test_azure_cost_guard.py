from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.azure_cost_guard import AzurePrice, run_azure_student_cost_guard


def _prices() -> dict[str, AzurePrice]:
    return {
        "vm:Standard_B2ats_v2": AzurePrice("vm:Standard_B2ats_v2", "hour", 0.0094),
        "vm:Standard_B2s": AzurePrice("vm:Standard_B2s", "hour", 0.0416),
        "postgres:B1MS": AzurePrice("postgres:B1MS", "hour", 0.017),
        "public_ip:standard_static": AzurePrice("public_ip:standard_static", "hour", 0.005),
        "disk:standard_ssd_64": AzurePrice("disk:standard_ssd_64", "month", 2.4),
        "blob:hot_lrs_gb": AzurePrice("blob:hot_lrs_gb", "gb_month", 0.0184),
    }


def test_azure_student_cost_guard_passes_low_cost_vm_only_plan(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_azure_student_cost_guard(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        price_provider=lambda _region: _prices(),
        vm_sku="Standard_B2ats_v2",
        include_managed_postgres=False,
        disk_gib=64,
        blob_gib=10,
        include_public_ip=False,
        monthly_cap_usd=10.0,
        timestamp="2026-06-12T06:07:08Z",
    )

    assert result["status"] == "pass"
    assert result["monthlyEstimateUsd"] < 10
    assert result["artifactPath"].endswith("artifacts/deployment/azure-cost-20260612T060708Z.json")
    assert Path(result["artifactPath"]).exists()
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    line_items = {item["id"]: item for item in result["lineItems"]}
    assert line_items["managed_postgres"]["monthlyUsd"] == 0
    assert line_items["public_ip"]["monthlyUsd"] == 0


def test_azure_student_cost_guard_fails_when_estimate_exceeds_cap(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_azure_student_cost_guard(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        price_provider=lambda _region: _prices(),
        vm_sku="Standard_B2s",
        include_managed_postgres=True,
        disk_gib=128,
        blob_gib=50,
        include_public_ip=True,
        monthly_cap_usd=10.0,
        timestamp="2026-06-12T06:07:08Z",
    )

    assert result["status"] == "fail"
    assert result["monthlyEstimateUsd"] > 10
    assert "exceeds monthly cap" in result["recommendation"]


def test_azure_cost_guard_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/azure_student_cost_guard.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--monthly-cap-usd" in result.stdout
    assert "--vm-sku" in result.stdout
