from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from getinfo.runtime.remote_vps_probe import run_remote_vps_probe


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_remote_vps_probe_writes_live_reachability_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        return _Proc(0, "getinfo-vps\n/opt/getinformation/repo\nLinux\n", "")

    result = run_remote_vps_probe(
        host="info",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        runner=runner,
        timeout_seconds=5,
        timestamp="2026-06-15T00:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["returncode"] == 0
    assert result["validation"]["status"] == "pass"
    assert "getinfo-vps" in result["stdoutTail"]
    assert Path(result["artifactPath"]).exists()
    assert commands[0][:7] == [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    assert commands[0][-2:] == ["info", "hostname && pwd && uname -s"]


def test_remote_vps_probe_blocks_placeholder_and_missing_key_without_ssh(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    commands: list[list[str]] = []

    def runner(cmd: list[str]) -> _Proc:
        commands.append(cmd)
        raise AssertionError("probe should not run with invalid local inputs")

    placeholder = run_remote_vps_probe(
        host="azureuser@<vm-public-ip>",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime-a")},
        runner=runner,
        timestamp="2026-06-15T00:01:00Z",
    )
    missing_key = run_remote_vps_probe(
        host="info",
        ssh_key=str(tmp_path / "missing-key"),
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime-b")},
        runner=runner,
        timestamp="2026-06-15T00:02:00Z",
    )

    assert placeholder["status"] == "fail"
    assert "placeholder_host" in placeholder["validation"]["blockers"]
    assert missing_key["status"] == "fail"
    assert "missing_ssh_key" in missing_key["validation"]["blockers"]
    assert commands == []


def test_remote_vps_probe_records_timeout_or_network_failure(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    def runner(cmd: list[str]) -> _Proc:
        return _Proc(255, "", "ssh: connect to host 203.0.113.10 port 22: Operation timed out")

    result = run_remote_vps_probe(
        host="info",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime")},
        runner=runner,
        timestamp="2026-06-15T00:03:00Z",
    )

    assert result["status"] == "fail"
    assert result["returncode"] == 255
    assert "Operation timed out" in result["stderrTail"]
    assert Path(result["artifactPath"]).exists()


def test_remote_vps_probe_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/remote_vps_probe.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Probe live SSH reachability" in result.stdout
    assert "--host" in result.stdout
