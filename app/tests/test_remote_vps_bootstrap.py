from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.remote_vps_bootstrap import run_remote_vps_bootstrap


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_remote_vps_bootstrap_uploads_bundle_runs_restore_acceptance_and_writes_receipt(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "getinformation-runtime-20260613T071500Z.tar.gz"
    bundle.write_bytes(b"bundle")
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        if cmd[0] == "ssh":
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
        if cmd[0] == "scp":
            return _Proc(0, "", "")
        raise AssertionError(f"unexpected command: {cmd}")

    result = run_remote_vps_bootstrap(
        host="azureuser@example.test",
        ssh_key="/tmp/fake-key",
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        remote_repo="/opt/getinformation/repo",
        remote_home="/opt/getinformation",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        runner=runner,
        timestamp="2026-06-13T08:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["upload"]["status"] == "pass"
    assert result["upload"]["remoteBundlePath"] == "/opt/getinformation/incoming/getinformation-runtime-20260613T071500Z.tar.gz"
    assert result["remote"]["status"] == "pass"
    assert result["restoreAcceptance"]["status"] == "pass"
    assert Path(result["receiptPath"]).exists()
    assert commands[0][:4] == ["ssh", "-i", "/tmp/fake-key", "azureuser@example.test"]
    assert "mkdir -p /opt/getinformation/incoming" in commands[0][-1]
    assert commands[1] == [
        "scp",
        "-i",
        "/tmp/fake-key",
        str(bundle),
        "azureuser@example.test:/opt/getinformation/incoming/getinformation-runtime-20260613T071500Z.tar.gz",
    ]
    bootstrap_cmd = commands[2][-1]
    assert "git clone https://example.test/getinformation-codex.git /opt/getinformation/repo" in bootstrap_cmd
    assert "scripts/bootstrap_runtime.py --profile vps_public" in bootstrap_cmd
    assert "scripts/restore_acceptance.py --bundle /opt/getinformation/incoming/getinformation-runtime-20260613T071500Z.tar.gz" in bootstrap_cmd


def test_remote_vps_bootstrap_fails_without_existing_bundle(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    result = run_remote_vps_bootstrap(
        host="azureuser@example.test",
        bundle_path=tmp_path / "missing.tar.gz",
        repo_url="https://example.test/getinformation-codex.git",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        timestamp="2026-06-13T08:00:00Z",
    )

    assert result["status"] == "fail"
    assert result["upload"]["status"] == "skipped_missing_bundle"
    assert result["remote"] is None
    assert Path(result["receiptPath"]).exists()


def test_remote_vps_bootstrap_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/remote_vps_bootstrap.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Bootstrap a VPS runtime over SSH" in result.stdout
    assert "--bundle" in result.stdout
