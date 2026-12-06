from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from getinfo.runtime.remote_vps_acceptance import run_remote_vps_acceptance


def _valid_vps_artifact() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "status": "pass",
        "profile": "vps_public",
        "checks": [
            {"id": "vps.profile", "status": "pass"},
            {"id": "vps.host_identity", "status": "pass", "system": "Linux", "hasSystemdRuntime": True},
            {
                "id": "vps.public_source_coverage",
                "status": "pass",
                "sourceCount": 18,
                "sourceTypeCount": 9,
                "eventCount": 21,
                "eventSourceCount": 18,
            },
        ],
        "deployment": {"status": "pass", "includeHealth": True},
    }


def _valid_webui_artifact() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "status": "pass",
        "profile": "vps_public",
        "endpointSummary": {"passed": 5, "failed": 0, "total": 5},
        "checks": [
            {"id": "webui_remote.profile", "status": "pass"},
            {"id": "webui_remote.runtime_doctor", "status": "pass"},
            {"id": "webui_remote.ops_feed", "status": "pass"},
            {"id": "webui_remote.latest_report", "status": "pass"},
            {"id": "webui_remote.source_monitor", "status": "pass"},
            {"id": "webui_remote.healthz", "status": "pass"},
        ],
    }


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_remote_vps_acceptance_runs_remote_command_fetches_artifacts_and_imports(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    local_runtime = tmp_path / "local-runtime"
    ssh_key = tmp_path / "fake-key"
    ssh_key.write_text("fake private key for mocked ssh acceptance\n", encoding="utf-8")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        if cmd[0] == "ssh":
            return _Proc(
                0,
                json.dumps(
                        {
                            "status": "pass",
                            "artifactPath": "/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T120000Z.json",
                            "checks": [
                                {
                                    "id": "vps.public_source_coverage",
                                    "status": "pass",
                                    "artifactPath": "/opt/getinformation/artifacts/runs/2026-06-13/remote_public_source_coverage_acceptance/source-coverage.json",
                                }
                            ],
                            "webuiRemoteAcceptance": {
                                "artifactPath": "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T120000Z.json"
                            },
                    }
                ),
            )
        if cmd[0] == "scp":
            target_dir = Path(cmd[-1])
            target_dir.mkdir(parents=True, exist_ok=True)
            (target_dir / "vps-acceptance-20260613T120000Z.json").write_text(
                json.dumps(_valid_vps_artifact()),
                encoding="utf-8",
            )
            (target_dir / "webui-remote-acceptance-20260613T120000Z.json").write_text(
                json.dumps(_valid_webui_artifact()),
                encoding="utf-8",
            )
            (target_dir / "source-coverage.json").write_text(
                json.dumps(
                    {
                        "status": "pass",
                        "collector": "source_coverage",
                        "dry_run": False,
                        "source_count": 18,
                        "source_type_count": 9,
                        "event_count": 21,
                        "event_source_count": 18,
                    }
                ),
                encoding="utf-8",
            )
            return _Proc(0)
        raise AssertionError(f"unexpected command: {cmd}")

    result = run_remote_vps_acceptance(
        host="azureuser@example.test",
        ssh_key=str(ssh_key),
        remote_repo="/opt/getinformation/repo",
        local_profile="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(local_runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        azure_region="southeastasia",
        azure_monthly_cap_usd=15.0,
        runner=runner,
        timestamp="2026-06-13T12:30:00Z",
    )

    assert result["status"] == "pass"
    assert result["preflight"]["status"] == "pass"
    assert result["remote"]["status"] == "pass"
    assert result["fetch"]["remoteArtifactSources"] == [
        "/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T120000Z.json",
        "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T120000Z.json",
        "/opt/getinformation/artifacts/runs/2026-06-13/remote_public_source_coverage_acceptance/source-coverage.json",
    ]
    assert result["import"]["importedCount"] == 2
    assert result["import"]["evidenceImportedCount"] == 1
    assert (local_runtime / "artifacts" / "deployment" / "vps-acceptance-20260613T120000Z.json").exists()
    assert (local_runtime / "artifacts" / "deployment" / "proof-evidence" / "source-coverage.json").exists()
    preflight_cmd = commands[0]
    assert preflight_cmd[:4] == ["ssh", "-i", str(ssh_key), "azureuser@example.test"]
    assert "scripts/vps_acceptance.py --help" in preflight_cmd[-1]
    assert "test -f scripts/run_contract.py" in preflight_cmd[-1]
    assert "test -f contracts/public-source-coverage.yaml" in preflight_cmd[-1]
    assert "scripts/run_contract.py --help" in preflight_cmd[-1]
    assert "/opt/getinformation/repo/.venv/bin/python scripts/run_contract.py --help" in preflight_cmd[-1]
    assert "/opt/getinformation/repo/.venv/bin/python scripts/vps_acceptance.py --help" in preflight_cmd[-1]
    assert "/opt/getinformation/repo/.venv/bin/python scripts/webui_remote_acceptance.py --help" in preflight_cmd[-1]
    assert "artifacts/deployment" in preflight_cmd[-1]
    ssh_cmd = commands[1]
    assert ssh_cmd[:4] == ["ssh", "-i", str(ssh_key), "azureuser@example.test"]
    assert "/opt/getinformation/repo/.venv/bin/python scripts/vps_acceptance.py" in ssh_cmd[-1]
    assert "/opt/getinformation/repo/.venv/bin/python scripts/run_contract.py --contract contracts/public-source-coverage.yaml" in ssh_cmd[-1]
    assert "--run-id remote_public_source_coverage_acceptance >/dev/null &&" in ssh_cmd[-1]
    assert "&& /opt/getinformation/repo/.venv/bin/python scripts/vps_acceptance.py" in ssh_cmd[-1]
    assert "--profile vps_public" in ssh_cmd[-1]
    assert "--webui-url http://127.0.0.1:8765" in ssh_cmd[-1]
    assert "--azure-region southeastasia" in ssh_cmd[-1]
    assert "--azure-monthly-cap-usd 15" in ssh_cmd[-1]
    scp_cmd = commands[2]
    assert scp_cmd[:3] == ["scp", "-i", str(ssh_key)]
    assert scp_cmd[3] == "azureuser@example.test:/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T120000Z.json"
    assert scp_cmd[4] == "azureuser@example.test:/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T120000Z.json"
    assert scp_cmd[5] == "azureuser@example.test:/opt/getinformation/artifacts/runs/2026-06-13/remote_public_source_coverage_acceptance/source-coverage.json"
    assert Path(scp_cmd[-1]).name == "deployment"


def test_remote_vps_acceptance_stops_before_acceptance_when_preflight_fails(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        return _Proc(1, "", "scripts/vps_acceptance.py missing")

    result = run_remote_vps_acceptance(
        host="azureuser@example.test",
        remote_repo="/opt/getinformation/repo",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        runner=runner,
        timestamp="2026-06-13T12:29:00Z",
    )

    assert result["status"] == "fail"
    assert result["preflight"]["status"] == "fail"
    assert result["preflight"]["returncode"] == 1
    assert "vps_acceptance.py missing" in result["preflight"]["stderr"]
    assert result["remote"] is None
    assert result["fetch"] is None
    assert result["remediation"]["kind"] == "remote_bootstrap_required"
    assert "scripts/remote_vps_bootstrap.py" in result["remediation"]["localBootstrapCommand"]
    assert any("git clone" in command for command in result["remediation"]["bootstrapCommands"])
    assert any("scripts/bootstrap_runtime.py --profile vps_public" in command for command in result["remediation"]["bootstrapCommands"])
    assert any("scripts/restore_acceptance.py --bundle" in command for command in result["remediation"]["bootstrapCommands"])
    assert any("scripts/vps_acceptance.py --profile vps_public" in command for command in result["remediation"]["bootstrapCommands"])
    assert len(commands) == 1
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_acceptance_does_not_import_when_remote_fails(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    def runner(cmd: list[str]) -> _Proc:
        if "scripts/vps_acceptance.py --help" in cmd[-1]:
            return _Proc(0, "preflight ok", "")
        return _Proc(1, "", "remote acceptance failed")

    result = run_remote_vps_acceptance(
        host="azureuser@example.test",
        remote_repo="/opt/getinformation/repo",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        runner=runner,
        timestamp="2026-06-13T12:31:00Z",
    )

    assert result["status"] == "fail"
    assert result["remote"]["returncode"] == 1
    assert result["import"] is None


def test_remote_vps_acceptance_stops_locally_when_host_is_placeholder(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError(f"should not execute remote acceptance with placeholder host: {cmd}")

    result = run_remote_vps_acceptance(
        host="azureuser@<vm-public-ip>",
        ssh_key=None,
        remote_repo="/opt/getinformation/repo",
        local_profile="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runner=runner,
        timestamp="2026-06-13T12:32:00Z",
    )

    assert result["status"] == "fail"
    assert result["validation"]["status"] == "fail"
    assert "placeholder_host" in result["validation"]["blockers"]
    assert result["preflight"] is None
    assert result["remote"] is None
    assert result["fetch"] is None
    assert result["import"] is None
    assert commands == []
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_acceptance_stops_locally_when_ssh_key_is_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError(f"should not execute remote acceptance with missing ssh key: {cmd}")

    result = run_remote_vps_acceptance(
        host="azureuser@example.test",
        ssh_key=str(tmp_path / "missing_getinfo_azure_ed25519"),
        remote_repo="/opt/getinformation/repo",
        local_profile="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runner=runner,
        timestamp="2026-06-13T12:33:00Z",
    )

    assert result["status"] == "fail"
    assert result["validation"]["status"] == "fail"
    assert "missing_ssh_key" in result["validation"]["blockers"]
    assert commands == []


def test_remote_vps_acceptance_validate_only_writes_non_proof_receipt_without_ssh(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    ssh_key = tmp_path / "getinfo_azure_ed25519"
    ssh_key.write_text("fake private key for validate-only acceptance\n", encoding="utf-8")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError(f"validate-only should not execute remote command: {cmd}")

    result = run_remote_vps_acceptance(
        host="azureuser@example.test",
        ssh_key=str(ssh_key),
        remote_repo="/opt/getinformation/repo",
        local_profile="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runner=runner,
        validate_only=True,
        timestamp="2026-06-13T12:34:00Z",
    )

    assert result["status"] == "validation_pass"
    assert result["mode"] == "validate_only"
    assert result["validation"]["status"] == "pass"
    assert result["preflight"] is None
    assert result["remote"] is None
    assert result["fetch"] is None
    assert result["import"] is None
    assert commands == []
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_acceptance_cli_validate_only_exits_zero_without_production_pass(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    ssh_key = tmp_path / "getinfo_azure_ed25519"
    ssh_key.write_text("fake private key for cli validate-only acceptance\n", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "scripts/remote_vps_acceptance.py",
            "--validate-only",
            "--host",
            "azureuser@example.test",
            "--ssh-key",
            str(ssh_key),
            "--local-profile",
            "local_dev",
            "--repo-root",
            str(repo),
        ],
        cwd=repo,
        env={
            "PATH": "/usr/bin:/bin",
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "local_dev",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["status"] == "validation_pass"
    assert payload["mode"] == "validate_only"
    assert payload["validation"]["status"] == "pass"
    assert payload["preflight"] is None


def test_remote_vps_acceptance_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/remote_vps_acceptance.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Run VPS acceptance over SSH" in result.stdout
    assert "--host" in result.stdout
    assert "--azure-region" in result.stdout
    assert "--azure-monthly-cap-usd" in result.stdout
