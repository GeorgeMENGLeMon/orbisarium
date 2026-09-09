from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from getinfo.runtime.local_postgres import bootstrap_local_postgres_primary


@dataclass
class FakeProc:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class FakeRunner:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **kwargs) -> FakeProc:  # noqa: ANN001
        self.commands.append(command)
        if command[:4] == ["sudo", "-u", "postgres", "psql", "-tAc"]:
            sql = command[-1]
            if "FROM pg_roles" in sql:
                return FakeProc(0, "")
            if "FROM pg_database" in sql:
                return FakeProc(0, "")
        return FakeProc(0, "")


def test_local_postgres_bootstrap_dry_run_plans_private_socket_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("CREATE TABLE IF NOT EXISTS smoke (id TEXT PRIMARY KEY);\n", encoding="utf-8")
    runtime = tmp_path / "runtime"

    result = bootstrap_local_postgres_primary(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        execute=False,
        timestamp="2026-06-18T01:02:03+00:00",
    )

    assert result["status"] == "pass"
    assert result["role"] == "azureuser"
    assert result["database"] == "getinformation"
    assert result["databaseUrlPreview"] == "postgresql:///getinformation?host=/var/run/postgresql"
    assert any(command[:3] == ["sudo", "systemctl", "enable"] for command in result["commands"])
    assert "password" not in json.dumps(result).lower()


def test_local_postgres_bootstrap_execute_writes_env_and_redacted_artifact(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("CREATE TABLE IF NOT EXISTS smoke (id TEXT PRIMARY KEY);\n", encoding="utf-8")
    runtime = tmp_path / "runtime"
    runner = FakeRunner()

    monkeypatch.setattr("shutil.which", lambda command: f"/usr/bin/{command}")

    result = bootstrap_local_postgres_primary(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        execute=True,
        runner=runner,
        timestamp="2026-06-18T01:02:03+00:00",
    )

    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_text = env_file.read_text(encoding="utf-8")
    artifact = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert result["status"] == "pass"
    assert 'GETINFO_DATABASE_URL="postgresql:///getinformation?host=/var/run/postgresql"' in env_text
    assert artifact["databaseUrlConfigured"] is True
    assert "postgresql:///getinformation?host=/var/run/postgresql" in artifact["databaseUrlPreview"]
    assert "secret-marker" not in json.dumps(artifact).lower()
    assert "password" not in json.dumps(artifact).lower()
    assert any(command[:4] == ["sudo", "-u", "postgres", "createdb"] for command in runner.commands)


def test_local_postgres_bootstrap_rejects_unsafe_database_name(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    try:
        bootstrap_local_postgres_primary(
            profile_name="vps_public",
            repo_root=repo,
            env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
            database_name="bad;drop",
        )
    except ValueError as exc:
        assert "Unsafe PostgreSQL database name" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("unsafe database name should fail")
