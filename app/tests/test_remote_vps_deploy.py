from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.remote_vps_deploy import run_remote_vps_deploy


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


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


def test_remote_vps_deploy_bootstraps_then_runs_acceptance_and_writes_receipt(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "getinformation-runtime-20260613T071500Z.tar.gz"
    bundle.write_bytes(b"bundle")
    ssh_key = tmp_path / "fake-key"
    ssh_key.write_text("fake private key for mocked ssh runner\n", encoding="utf-8")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        if cmd[0] == "ssh" and "mkdir -p /opt/getinformation/incoming" in cmd[-1]:
            return _Proc(0, "", "")
        if cmd[0] == "ssh" and "restore_acceptance.py" in cmd[-1]:
            return _Proc(
                0,
                json.dumps(
                    {
                        "status": "pass",
                        "restoreMode": "portable_runtime_bundle",
                        "artifactPath": "/opt/getinformation/artifacts/deployment/restore-acceptance-20260613T080000Z.json",
                        }
                ),
            )
        if cmd[0] == "ssh" and "scripts/vps_acceptance.py --help" in cmd[-1]:
            return _Proc(0, "preflight ok", "")
        if cmd[0] == "ssh" and "scripts/vps_acceptance.py" in cmd[-1]:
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
            if cmd[-1].endswith("deployment"):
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
            return _Proc(0, "", "")
        raise AssertionError(f"unexpected command: {cmd}")

    result = run_remote_vps_deploy(
        host="azureuser@example.test",
        ssh_key=str(ssh_key),
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T13:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["bootstrap"]["status"] == "pass"
    assert result["acceptance"]["status"] == "pass"
    assert result["acceptance"]["import"]["importedCount"] == 2
    assert result["acceptance"]["import"]["evidenceImportedCount"] == 1
    assert result["proofVerification"]["status"] == "pass"
    assert result["proofVerification"]["completeProof"] is True
    assert Path(result["proofVerification"]["receiptPath"]).exists()
    assert Path(result["receiptPath"]).exists()
    assert "remote-vps-bootstrap" in Path(result["bootstrap"]["receiptPath"]).name
    assert any("restore_acceptance.py" in cmd[-1] for cmd in commands if cmd[0] == "ssh")
    assert any("scripts/vps_acceptance.py" in cmd[-1] for cmd in commands if cmd[0] == "ssh")
    assert any("scripts/run_contract.py --contract contracts/public-source-coverage.yaml" in cmd[-1] for cmd in commands if cmd[0] == "ssh")


def test_remote_vps_deploy_stops_when_bootstrap_fails(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        if cmd[0] == "ssh":
            return _Proc(1, "", "cannot create incoming")
        raise AssertionError(f"unexpected command after failed bootstrap: {cmd}")

    result = run_remote_vps_deploy(
        host="azureuser@example.test",
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T13:10:00Z",
    )

    assert result["status"] == "fail"
    assert result["bootstrap"]["status"] == "fail"
    assert result["acceptance"] is None
    assert result["proofVerification"] is None
    assert len(commands) == 1
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_deploy_stops_locally_when_required_inputs_are_placeholders(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError(f"should not execute remote command with placeholder inputs: {cmd}")

    result = run_remote_vps_deploy(
        host="azureuser@<vm-public-ip>",
        bundle_path=bundle,
        repo_url="<YOUR_REPO_URL>",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T13:20:00Z",
    )

    assert result["status"] == "fail"
    assert result["bootstrap"] is None
    assert result["acceptance"] is None
    assert result["proofVerification"] is None
    assert result["validation"]["status"] == "fail"
    assert "placeholder_host" in result["validation"]["blockers"]
    assert "placeholder_repo_url" in result["validation"]["blockers"]
    assert commands == []
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_deploy_stops_locally_when_ssh_key_is_placeholder_or_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError(f"should not execute remote command with invalid ssh key: {cmd}")

    placeholder = run_remote_vps_deploy(
        host="azureuser@example.test",
        ssh_key="<path-to-ssh-key>",
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T13:30:00Z",
    )
    missing = run_remote_vps_deploy(
        host="azureuser@example.test",
        ssh_key=str(tmp_path / "missing_ed25519"),
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T13:31:00Z",
    )

    assert placeholder["status"] == "fail"
    assert "placeholder_ssh_key" in placeholder["validation"]["blockers"]
    assert missing["status"] == "fail"
    assert "missing_ssh_key" in missing["validation"]["blockers"]
    assert commands == []


def test_remote_vps_deploy_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/remote_vps_deploy.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Bootstrap and verify a GetInformation VPS over SSH" in result.stdout
    assert "--bundle" in result.stdout


def test_remote_vps_deploy_cli_validate_only_writes_receipt_without_ssh(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "runtime-bundle.tar.gz"
    bundle.write_bytes(b"bundle")

    result = subprocess.run(
        [
            sys.executable,
            "scripts/remote_vps_deploy.py",
            "--validate-only",
            "--host",
            "azureuser@example.test",
            "--bundle",
            str(bundle),
            "--repo-url",
            "https://example.test/getinformation-codex.git",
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
    assert payload["validation"]["status"] == "pass"
    assert payload["bootstrap"] is None
    assert payload["acceptance"] is None
    assert payload["proofVerification"] is None
    assert payload["mode"] == "validate_only"
    assert Path(payload["receiptPath"]).exists()
