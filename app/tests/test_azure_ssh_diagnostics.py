from __future__ import annotations

import subprocess
import sys
import json
from pathlib import Path

from getinfo.runtime.azure_ssh_diagnostics import run_azure_ssh_diagnostics


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _json(data: object) -> str:
    return json.dumps(data)


def test_azure_ssh_diagnostics_passes_when_vm_ip_and_nsg_rule_match(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        if cmd[:3] == ["az", "account", "show"]:
            return _Proc(0, _json({"id": "sub", "name": "Azure for Students"}), "")
        if cmd[:3] == ["az", "vm", "get-instance-view"]:
            return _Proc(0, _json({"instanceView": {"statuses": [{"code": "PowerState/running", "displayStatus": "VM running"}]}}), "")
        if cmd[:3] == ["az", "vm", "list-ip-addresses"]:
            return _Proc(0, _json([{"virtualMachine": {"network": {"publicIpAddresses": [{"ipAddress": "20.205.235.189"}]}}}]), "")
        if cmd[:4] == ["az", "network", "nsg", "list"]:
            return _Proc(
                0,
                _json(
                    [
                        {
                            "name": "nsg-getinfo",
                            "securityRules": [
                                {
                                    "name": "AllowSshFromHome",
                                    "access": "Allow",
                                    "direction": "Inbound",
                                    "protocol": "Tcp",
                                    "sourceAddressPrefix": "198.51.100.10/32",
                                    "destinationPortRange": "22",
                                }
                            ],
                        }
                    ]
                ),
                "",
            )
        raise AssertionError(f"unexpected command: {cmd}")

    result = run_azure_ssh_diagnostics(
        resource_group="rg-getinformation-prod",
        vm_name="vm-getinformation-prod",
        expected_public_ip="20.205.235.189",
        source_cidr="198.51.100.10/32",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runner=runner,
        timestamp="2026-06-15T01:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["powerState"] == "VM running"
    assert result["publicIps"] == ["20.205.235.189"]
    assert result["sshRuleSummary"]["matchCount"] == 1
    assert {check["id"]: check["status"] for check in result["checks"]} == {
        "azure_cli_account": "pass",
        "azure_vm_query": "pass",
        "azure_vm_running": "pass",
        "azure_public_ip_present": "pass",
        "azure_public_ip_matches_ssh_alias": "pass",
        "azure_nsg_ssh_rule": "pass",
    }
    assert Path(result["artifactPath"]).exists()
    assert any(cmd[:3] == ["az", "vm", "get-instance-view"] for cmd in commands)


def test_azure_ssh_diagnostics_flags_wrong_public_ip_and_missing_ssh_rule(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    def runner(cmd: list[str]) -> _Proc:
        if cmd[:3] == ["az", "account", "show"]:
            return _Proc(0, _json({"id": "sub"}), "")
        if cmd[:3] == ["az", "vm", "get-instance-view"]:
            return _Proc(0, _json({"instanceView": {"statuses": [{"code": "PowerState/running", "displayStatus": "VM running"}]}}), "")
        if cmd[:3] == ["az", "vm", "list-ip-addresses"]:
            return _Proc(0, _json([{"virtualMachine": {"network": {"publicIpAddresses": [{"ipAddress": "203.0.113.88"}]}}}]), "")
        if cmd[:4] == ["az", "network", "nsg", "list"]:
            return _Proc(0, _json([{"name": "nsg-getinfo", "securityRules": []}]), "")
        raise AssertionError(f"unexpected command: {cmd}")

    result = run_azure_ssh_diagnostics(
        resource_group="rg-getinformation-prod",
        vm_name="vm-getinformation-prod",
        expected_public_ip="20.205.235.189",
        source_cidr="198.51.100.10/32",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        runner=runner,
        timestamp="2026-06-15T01:01:00Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["azure_public_ip_matches_ssh_alias"]["status"] == "fail"
    assert checks["azure_nsg_ssh_rule"]["status"] == "fail"
    assert "SSH alias points" in checks["azure_public_ip_matches_ssh_alias"]["reason"]


def test_azure_ssh_diagnostics_handles_missing_az_cli(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    def runner(cmd: list[str]) -> _Proc:
        raise FileNotFoundError("az")

    result = run_azure_ssh_diagnostics(
        resource_group="rg",
        vm_name="vm",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        runner=runner,
        timestamp="2026-06-15T01:02:00Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["azure_cli_account"]["status"] == "fail"
    assert checks["azure_vm_query"]["status"] == "fail"


def test_azure_ssh_diagnostics_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/azure_ssh_diagnostics.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Diagnose Azure VM SSH reachability" in result.stdout
    assert "--resource-group" in result.stdout
