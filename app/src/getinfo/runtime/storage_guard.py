from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping


CommandRunner = Callable[[list[str]], dict[str, Any]]


def _default_command_runner(command: list[str]) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            command,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        return {"returncode": 127, "stdout": "", "stderr": str(exc)}
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def _enabled(env: Mapping[str, str], key: str, *, default: bool) -> bool:
    value = env.get(key)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _gib(value: float) -> int:
    return int(value * 1024**3)


def collect_runtime_path_sizes(
    runtime_home: str | Path,
    *,
    names: tuple[str, ...] = ("artifacts", "backups", "data", "logs"),
) -> dict[str, int]:
    """Count logical file bytes for budgeted runtime trees without following links."""

    home = Path(runtime_home).expanduser().resolve()
    totals: dict[str, int] = {}
    for name in names:
        root = home / name
        total = 0
        if root.is_dir():
            stack = [root]
            while stack:
                current = stack.pop()
                try:
                    entries = list(os.scandir(current))
                except OSError:
                    continue
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        totals[name] = total
    return totals


def evaluate_storage_guard(
    runtime_home: str | Path,
    *,
    env: Mapping[str, str] | None = None,
    disk_usage_fn=None,
    device_id_fn=None,
    command_runner: CommandRunner | None = None,
    path_sizes: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Return deterministic storage-policy checks without mutating the host."""

    values = dict(env or {})
    home = Path(runtime_home).expanduser().resolve()
    usage_fn = disk_usage_fn or shutil.disk_usage
    device_fn = device_id_fn or (lambda path: os.stat(path).st_dev)
    runner = command_runner or _default_command_runner
    checks: list[dict[str, Any]] = []

    usage = usage_fn(home)
    used_percent = 100.0 * usage.used / usage.total if usage.total else 100.0
    raw_critical_percent = str(values.get("GETINFO_DISK_CRITICAL_PERCENT") or "").strip()
    percent_policy_enforced = bool(raw_critical_percent)
    critical_percent = float(raw_critical_percent) if percent_policy_enforced else None
    capacity_failed = bool(
        percent_policy_enforced
        and critical_percent is not None
        and used_percent >= critical_percent
    )
    checks.append(
        {
            "id": "storage.capacity",
            "status": "fail" if capacity_failed else "pass",
            "enforced": percent_policy_enforced,
            "usedPercent": round(used_percent, 2),
            "criticalPercent": critical_percent,
            "freeBytes": int(usage.free),
            "reason": (
                f"runtime filesystem is {used_percent:.2f}% used"
                if capacity_failed
                else ""
            ),
        }
    )

    min_free_gib = float(values.get("GETINFO_DISK_MIN_FREE_GIB", "5"))
    min_free_bytes = _gib(min_free_gib)
    checks.append(
        {
            "id": "storage.free_floor",
            "status": "fail" if usage.free < min_free_bytes else "pass",
            "freeBytes": int(usage.free),
            "minimumFreeBytes": min_free_bytes,
            "reason": (
                f"runtime filesystem has less than {min_free_gib:g} GiB free"
                if usage.free < min_free_bytes
                else ""
            ),
        }
    )

    require_root = _enabled(values, "GETINFO_REQUIRE_ROOT_VOLUME", default=False)
    if require_root:
        try:
            runtime_device = int(device_fn(home))
            root_device = int(device_fn(Path("/")))
            same_device = runtime_device == root_device
            checks.append(
                {
                    "id": "storage.runtime_on_root",
                    "status": "pass" if same_device else "fail",
                    "reason": "runtime home is mounted on a separate filesystem" if not same_device else "",
                }
            )
        except OSError as exc:
            checks.append(
                {
                    "id": "storage.runtime_on_root",
                    "status": "fail",
                    "reason": f"unable to inspect runtime filesystem: {exc.__class__.__name__}",
                }
            )

    if "GETINFO_MAX_BLOCK_DISKS" in values:
        max_block_disks = int(values["GETINFO_MAX_BLOCK_DISKS"])
        block_devices = runner(["lsblk", "-dn", "-o", "TYPE"])
        if block_devices.get("returncode") != 0:
            checks.append(
                {
                    "id": "storage.block_disk_count",
                    "status": "fail",
                    "maximum": max_block_disks,
                    "reason": "unable to inspect block-device topology",
                }
            )
        else:
            disk_count = sum(
                1
                for line in str(block_devices.get("stdout") or "").splitlines()
                if line.strip() == "disk"
            )
            checks.append(
                {
                    "id": "storage.block_disk_count",
                    "status": "fail" if disk_count > max_block_disks else "pass",
                    "count": disk_count,
                    "maximum": max_block_disks,
                    "reason": (
                        f"host exposes {disk_count} block disks; policy allows {max_block_disks}"
                        if disk_count > max_block_disks
                        else ""
                    ),
                }
            )

    budget_env = {
        "artifacts": "GETINFO_ARTIFACT_BUDGET_GIB",
        "backups": "GETINFO_BACKUP_BUDGET_GIB",
        "data": "GETINFO_DATA_BUDGET_GIB",
        "logs": "GETINFO_LOG_BUDGET_GIB",
    }
    for name, size_bytes in sorted((path_sizes or {}).items()):
        env_key = budget_env.get(name)
        if env_key is None or env_key not in values:
            continue
        budget_gib = float(values[env_key])
        budget_bytes = _gib(budget_gib)
        checks.append(
            {
                "id": f"storage.path_budget.{name}",
                "status": "fail" if int(size_bytes) > budget_bytes else "pass",
                "sizeBytes": int(size_bytes),
                "budgetBytes": budget_bytes,
                "reason": (
                    f"{name} exceeds its {budget_gib:g} GiB storage budget"
                    if int(size_bytes) > budget_bytes
                    else ""
                ),
            }
        )

    return {
        "status": "fail" if any(item["status"] == "fail" for item in checks) else "pass",
        "runtimeHome": str(home),
        "checks": checks,
    }
