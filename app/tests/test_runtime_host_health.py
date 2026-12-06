from __future__ import annotations

import json
from collections import namedtuple
from datetime import UTC, datetime, timedelta
from pathlib import Path

from getinfo.runtime.health_monitor import run_host_runtime_checks
from getinfo.runtime.profile import resolve_runtime_profile


class _Response:
    def __init__(self, status: int, body: bytes = b"ok") -> None:
        self.status = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size: int = -1) -> bytes:
        return self._body[:size] if size >= 0 else self._body


def test_host_health_detects_full_disk_dead_postgres_failed_units_and_false_webui(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "runtime"
    backup = runtime / "backups/runtime-bundles/getinformation-runtime-old.tar.gz"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"old")
    old = datetime(2026, 7, 1, tzinfo=UTC).timestamp()
    backup.touch()
    import os

    os.utime(backup, (old, old))
    profile = resolve_runtime_profile(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_DATABASE_URL": "postgresql://secret-user:secret-pass@localhost/getinfo",
        },
        repo_root=tmp_path / "repo",
    )
    usage = namedtuple("usage", "total used free")

    def command_runner(command: list[str]) -> dict[str, object]:
        if command[0] == "pg_isready":
            return {"returncode": 2, "stdout": "", "stderr": "no response"}
        return {
            "returncode": 0,
            "stdout": "getinfo-daily-heavy.service loaded failed failed\n",
            "stderr": "",
        }

    def opener(request, timeout=0):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        if url.endswith("/healthz"):
            return _Response(200, b'{"status":"pass"}')
        raise TimeoutError("dashboard root timed out")

    result = run_host_runtime_checks(
        profile,
        env={
            "GETINFO_REQUIRE_POSTGRES": "1",
            "GETINFO_REQUIRE_WEBUI": "1",
            "GETINFO_BACKUP_MAX_AGE_HOURS": "24",
        },
        command_runner=command_runner,
        url_opener=opener,
        disk_usage_fn=lambda path: usage(total=100, used=100, free=0),
        now=datetime(2026, 7, 10, tzinfo=UTC),
    )

    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert {
        "host.disk_capacity",
        "host.postgres_ready",
        "host.systemd_failed_units",
        "host.webui_root",
        "host.backup_freshness",
    } <= failed
    assert "secret-pass" not in json.dumps(result)


def test_host_health_passes_when_every_required_surface_is_live(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    backup = runtime / "backups/runtime-bundles/getinformation-runtime-current.tar.gz"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"current")
    profile = resolve_runtime_profile(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_DATABASE_URL": "postgresql://localhost/getinfo",
        },
        repo_root=tmp_path / "repo",
    )
    usage = namedtuple("usage", "total used free")

    result = run_host_runtime_checks(
        profile,
        env={"GETINFO_REQUIRE_POSTGRES": "1", "GETINFO_REQUIRE_WEBUI": "1"},
        command_runner=lambda command: {"returncode": 0, "stdout": "", "stderr": ""},
        url_opener=lambda request, timeout=0: _Response(200, b"ok"),
        disk_usage_fn=lambda path: usage(total=100, used=40, free=60),
        now=datetime.now(UTC) + timedelta(seconds=1),
    )

    assert result["status"] == "pass"


def test_host_health_surfaces_storage_guard_topology_failure(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    backup = runtime / "backups/runtime-bundles/getinformation-runtime-current.tar.gz"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"current")
    profile = resolve_runtime_profile(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime)},
        repo_root=tmp_path / "repo",
    )
    usage = namedtuple("usage", "total used free")

    def command_runner(command: list[str]) -> dict[str, object]:
        if command[0] == "lsblk":
            return {"returncode": 0, "stdout": "disk\ndisk\nrom\n", "stderr": ""}
        return {"returncode": 0, "stdout": "", "stderr": ""}

    result = run_host_runtime_checks(
        profile,
        env={
            "GETINFO_ENABLE_STORAGE_GUARD": "1",
            "GETINFO_MAX_BLOCK_DISKS": "1",
            "GETINFO_REQUIRE_ROOT_VOLUME": "0",
            "GETINFO_REQUIRE_POSTGRES": "0",
            "GETINFO_REQUIRE_WEBUI": "0",
        },
        command_runner=command_runner,
        disk_usage_fn=lambda path: usage(total=64 * 1024**3, used=20 * 1024**3, free=44 * 1024**3),
        now=datetime.now(UTC) + timedelta(seconds=1),
    )

    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert "storage.block_disk_count" in failed


def test_host_health_uses_process_environment_when_env_is_not_injected(
    tmp_path: Path,
    monkeypatch,
) -> None:
    runtime = tmp_path / "runtime"
    backup = runtime / "backups/runtime-bundles/getinformation-runtime-current.tar.gz"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"current")
    profile = resolve_runtime_profile(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime)},
        repo_root=tmp_path / "repo",
    )
    usage = namedtuple("usage", "total used free")
    monkeypatch.setenv("GETINFO_ENABLE_STORAGE_GUARD", "1")
    monkeypatch.setenv("GETINFO_MAX_BLOCK_DISKS", "1")
    monkeypatch.setenv("GETINFO_REQUIRE_ROOT_VOLUME", "0")
    monkeypatch.setenv("GETINFO_REQUIRE_POSTGRES", "0")
    monkeypatch.setenv("GETINFO_REQUIRE_WEBUI", "0")

    def command_runner(command: list[str]) -> dict[str, object]:
        if command[0] == "lsblk":
            return {"returncode": 0, "stdout": "disk\ndisk\n", "stderr": ""}
        return {"returncode": 0, "stdout": "", "stderr": ""}

    result = run_host_runtime_checks(
        profile,
        command_runner=command_runner,
        disk_usage_fn=lambda path: usage(total=64 * 1024**3, used=20 * 1024**3, free=44 * 1024**3),
        now=datetime.now(UTC) + timedelta(seconds=1),
    )

    assert any(
        check["id"] == "storage.block_disk_count" and check["status"] == "fail"
        for check in result["checks"]
    )
