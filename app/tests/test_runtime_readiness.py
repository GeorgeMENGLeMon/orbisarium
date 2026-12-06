from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.readiness import run_runtime_readiness


def _command_resolver(missing: set[str] | None = None):
    missing = missing or set()

    def resolve(command: str) -> str | None:
        if command in missing:
            return None
        return f"/usr/bin/{command}"

    return resolve


def test_runtime_readiness_writes_artifact_and_allows_optional_missing_tools(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_RUNTIME_PROFILE="vps_public"\n', encoding="utf-8")
    env_file.chmod(0o600)

    result = run_runtime_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(missing={"rclone"}),
        timestamp="2026-06-12T04:05:06Z",
    )

    assert result["status"] == "pass"
    assert result["databaseUrlConfigured"] is False
    assert result["databaseUrlRequired"] is False
    assert result["artifactPath"].endswith("artifacts/readiness/runtime-readiness-20260612T040506Z.json")
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["profile.resolved"]["status"] == "pass"
    assert checks["command.git"]["status"] == "pass"
    assert checks["command.rclone"]["status"] == "warn"
    assert checks["secrets.env_file_permissions"]["status"] == "pass"
    assert checks["database.url_configured"]["status"] == "warn"
    artifact = Path(result["artifactPath"])
    assert artifact.exists()
    persisted = json.loads(artifact.read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"


def test_runtime_readiness_can_require_database_url_from_secret_env_file(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(
        'GETINFO_RUNTIME_PROFILE="vps_public"\n'
        'GETINFO_DATABASE_URL="postgresql://getinfo:secret-marker@127.0.0.1:5432/getinformation"\n',
        encoding="utf-8",
    )
    env_file.chmod(0o600)

    result = run_runtime_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        require_database_url=True,
        timestamp="2026-06-12T04:05:06Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "pass"
    assert result["databaseUrlConfigured"] is True
    assert result["databaseUrlRequired"] is True
    assert checks["database.url_configured"]["status"] == "pass"
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["databaseUrlConfigured"] is True
    assert "secret-marker" not in json.dumps(persisted)


def test_runtime_readiness_fails_when_database_url_required_but_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_RUNTIME_PROFILE="vps_public"\n', encoding="utf-8")
    env_file.chmod(0o600)

    result = run_runtime_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        require_database_url=True,
        timestamp="2026-06-12T04:05:06Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert result["databaseUrlConfigured"] is False
    assert checks["database.url_configured"]["status"] == "fail"


def test_runtime_readiness_fails_missing_required_command(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_runtime_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(missing={"git"}),
        timestamp="2026-06-12T04:05:06Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["command.git"]["status"] == "fail"


def test_runtime_readiness_fails_when_env_file_is_group_or_world_readable(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("CPA_API_KEY=secret\n", encoding="utf-8")
    env_file.chmod(0o644)

    result = run_runtime_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        timestamp="2026-06-12T04:05:06Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["secrets.env_file_permissions"]["status"] == "fail"
    assert "group/other readable" in checks["secrets.env_file_permissions"]["reason"]


def test_runtime_readiness_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/runtime_readiness.py", "--help"],
        cwd=repo,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--profile" in result.stdout
    assert "--require-rclone" in result.stdout
