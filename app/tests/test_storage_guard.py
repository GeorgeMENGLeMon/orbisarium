from __future__ import annotations

from collections import namedtuple
from pathlib import Path

from getinfo.runtime.storage_guard import collect_runtime_path_sizes, evaluate_storage_guard


DiskUsage = namedtuple("DiskUsage", "total used free")


def _runner_with_disk_count(count: int):
    def runner(command: list[str]) -> dict[str, object]:
        assert command == ["lsblk", "-dn", "-o", "TYPE"]
        return {
            "returncode": 0,
            "stdout": "\n".join(["disk"] * count + ["rom"]),
            "stderr": "",
        }

    return runner


def test_storage_guard_passes_for_bounded_single_disk_runtime(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={
            "GETINFO_DISK_CRITICAL_PERCENT": "75",
            "GETINFO_DISK_MIN_FREE_GIB": "15",
            "GETINFO_MAX_BLOCK_DISKS": "1",
            "GETINFO_REQUIRE_ROOT_VOLUME": "1",
        },
        disk_usage_fn=lambda path: DiskUsage(
            total=64 * 1024**3,
            used=20 * 1024**3,
            free=44 * 1024**3,
        ),
        device_id_fn=lambda path: 7,
        command_runner=_runner_with_disk_count(1),
    )

    assert result["status"] == "pass"
    assert {check["id"] for check in result["checks"]} == {
        "storage.capacity",
        "storage.free_floor",
        "storage.runtime_on_root",
        "storage.block_disk_count",
    }


def test_storage_guard_rejects_extra_disk_and_separate_runtime_volume(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={
            "GETINFO_MAX_BLOCK_DISKS": "1",
            "GETINFO_REQUIRE_ROOT_VOLUME": "1",
        },
        disk_usage_fn=lambda path: DiskUsage(
            total=128 * 1024**3,
            used=8 * 1024**3,
            free=120 * 1024**3,
        ),
        device_id_fn=lambda path: 2 if path == runtime else 1,
        command_runner=_runner_with_disk_count(2),
    )

    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert failed == {"storage.runtime_on_root", "storage.block_disk_count"}


def test_storage_guard_rejects_low_free_space_even_below_percent_limit(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={
            "GETINFO_DISK_CRITICAL_PERCENT": "90",
            "GETINFO_DISK_MIN_FREE_GIB": "15",
            "GETINFO_MAX_BLOCK_DISKS": "1",
        },
        disk_usage_fn=lambda path: DiskUsage(
            total=64 * 1024**3,
            used=52 * 1024**3,
            free=12 * 1024**3,
        ),
        device_id_fn=lambda path: 1,
        command_runner=_runner_with_disk_count(1),
    )

    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert failed == {"storage.free_floor"}


def test_storage_guard_enforces_path_budgets_when_supplied(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={
            "GETINFO_MAX_BLOCK_DISKS": "1",
            "GETINFO_ARTIFACT_BUDGET_GIB": "12",
            "GETINFO_BACKUP_BUDGET_GIB": "3",
        },
        disk_usage_fn=lambda path: DiskUsage(
            total=64 * 1024**3,
            used=20 * 1024**3,
            free=44 * 1024**3,
        ),
        device_id_fn=lambda path: 1,
        command_runner=_runner_with_disk_count(1),
        path_sizes={
            "artifacts": 13 * 1024**3,
            "backups": 2 * 1024**3,
        },
    )

    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert failed == {"storage.path_budget.artifacts"}


def test_collect_runtime_path_sizes_counts_files_without_following_symlinks(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    artifacts = runtime / "artifacts"
    backups = runtime / "backups"
    artifacts.mkdir(parents=True)
    backups.mkdir()
    (artifacts / "first.jsonl").write_bytes(b"12345")
    (artifacts / "second.json").write_bytes(b"123")
    (backups / "bundle.tar.gz").write_bytes(b"1234567")
    (artifacts / "outside-link").symlink_to(backups / "bundle.tar.gz")

    result = collect_runtime_path_sizes(runtime, names=("artifacts", "backups", "missing"))

    assert result == {"artifacts": 8, "backups": 7, "missing": 0}


def test_storage_guard_skips_linux_topology_without_explicit_host_policy(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={"GETINFO_DISK_MIN_FREE_GIB": "1"},
        disk_usage_fn=lambda path: DiskUsage(
            total=64 * 1024**3,
            used=20 * 1024**3,
            free=44 * 1024**3,
        ),
        device_id_fn=lambda path: 1,
        command_runner=lambda command: (_ for _ in ()).throw(
            AssertionError("lsblk must not run without an explicit VPS topology policy")
        ),
    )

    assert result["status"] == "pass"
    assert "storage.block_disk_count" not in {check["id"] for check in result["checks"]}


def test_storage_guard_does_not_apply_vps_percent_limit_without_explicit_policy(
    tmp_path: Path,
) -> None:
    """A shared workstation disk may be busy while the runtime still has safe headroom."""

    runtime = tmp_path / "runtime"
    runtime.mkdir()

    result = evaluate_storage_guard(
        runtime,
        env={"GETINFO_DISK_MIN_FREE_GIB": "15"},
        disk_usage_fn=lambda path: DiskUsage(
            total=460 * 1024**3,
            used=430 * 1024**3,
            free=30 * 1024**3,
        ),
        device_id_fn=lambda path: 1,
    )

    assert result["status"] == "pass"
    capacity = next(check for check in result["checks"] if check["id"] == "storage.capacity")
    assert capacity["status"] == "pass"
    assert capacity["enforced"] is False
    assert capacity["usedPercent"] > 90
