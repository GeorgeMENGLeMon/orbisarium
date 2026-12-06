from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.systemd import render_systemd_units
from getinfo.utils import load_data, utc_now, write_json

CommandRunner = Callable[[Sequence[str]], dict[str, Any]]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _is_manual_timer(timer: str) -> bool:
    return not timer.endswith(".timer") or timer.startswith("manual")


def _service_for_timer(timer: str) -> str:
    return timer.removesuffix(".timer") + ".service"


def _target_kind(target: str) -> str:
    if target.startswith("contracts/"):
        return "contract"
    if target.startswith("scripts/"):
        return "script"
    return "unknown"


def _load_schedules(path: Path) -> list[dict[str, Any]]:
    payload = load_data(path)
    schedules = payload.get("schedules")
    if not isinstance(schedules, list):
        raise ValueError(f"{path} must contain a schedules list")
    rows: list[dict[str, Any]] = []
    for item in schedules:
        if isinstance(item, dict):
            rows.append(item)
    return rows


def _base_schedule_checks(repo: Path, schedule: dict[str, Any]) -> list[dict[str, Any]]:
    schedule_id = str(schedule.get("id") or "")
    target = str(schedule.get("contract") or "")
    timer = str(schedule.get("systemd_timer") or "")
    manual = _is_manual_timer(timer)
    target_path = repo / target
    checks: list[dict[str, Any]] = [
        {
            "id": "schedule.id_present",
            "scheduleId": schedule_id,
            "status": "pass" if schedule_id else "fail",
            "reason": "" if schedule_id else "schedule id is missing",
        },
        {
            "id": "schedule.target_present",
            "scheduleId": schedule_id,
            "status": "pass" if target else "fail",
            "reason": "" if target else "contract/script path is missing",
        },
        {
            "id": "schedule.target_kind",
            "scheduleId": schedule_id,
            "status": "pass" if _target_kind(target) != "unknown" else "fail",
            "target": target,
            "kind": _target_kind(target),
            "reason": "" if _target_kind(target) != "unknown" else "target must live under contracts/ or scripts/",
        },
    ]
    if not target:
        return checks
    checks.append(
        {
            "id": "schedule.target_exists",
            "scheduleId": schedule_id,
            "status": "pass" if target_path.exists() else ("warn" if manual else "fail"),
            "path": str(target_path),
            "reason": "" if target_path.exists() else "manual target is not part of always-on autopilot" if manual else "scheduled target is missing",
        }
    )
    return checks


def _systemd_schedule_checks(repo: Path, schedule: dict[str, Any], *, rendered_names: set[str] | None) -> list[dict[str, Any]]:
    schedule_id = str(schedule.get("id") or "")
    target = str(schedule.get("contract") or "")
    timer = str(schedule.get("systemd_timer") or "")
    if _is_manual_timer(timer):
        return [
            {
                "id": "schedule.timer_manual",
                "scheduleId": schedule_id,
                "status": "warn",
                "timer": timer,
                "reason": "manual/on-demand schedule is intentionally outside always-on systemd autopilot",
            }
        ]
    service = _service_for_timer(timer)
    timer_path = repo / "systemd" / timer
    service_path = repo / "systemd" / service
    checks: list[dict[str, Any]] = [
        {
            "id": "schedule.timer_unit_exists",
            "scheduleId": schedule_id,
            "status": "pass" if timer_path.exists() else "fail",
            "unit": timer,
            "path": str(timer_path),
            "reason": "" if timer_path.exists() else "systemd timer unit is missing",
        },
        {
            "id": "schedule.service_unit_exists",
            "scheduleId": schedule_id,
            "status": "pass" if service_path.exists() else "fail",
            "unit": service,
            "path": str(service_path),
            "reason": "" if service_path.exists() else "systemd service unit is missing",
        },
    ]
    if service_path.exists() and target:
        service_text = service_path.read_text(encoding="utf-8")
        checks.append(
            {
                "id": "schedule.service_references_target",
                "scheduleId": schedule_id,
                "status": "pass" if target in service_text else "fail",
                "unit": service,
                "target": target,
                "reason": "" if target in service_text else "systemd service does not execute the configured target",
            }
        )
    if rendered_names is not None:
        checks.extend(
            [
                {
                    "id": "schedule.rendered_timer_exists",
                    "scheduleId": schedule_id,
                    "status": "pass" if timer in rendered_names else "fail",
                    "unit": timer,
                    "reason": "" if timer in rendered_names else "rendered systemd output is missing timer",
                },
                {
                    "id": "schedule.rendered_service_exists",
                    "scheduleId": schedule_id,
                    "status": "pass" if service in rendered_names else "fail",
                    "unit": service,
                    "reason": "" if service in rendered_names else "rendered systemd output is missing service",
                },
            ]
        )
    return checks


def _default_command_runner(command: Sequence[str]) -> dict[str, Any]:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=8, check=False)
    except Exception as exc:  # pragma: no cover - platform dependent
        return {
            "returncode": 127,
            "stdout": "",
            "stderr": str(exc),
            "errorType": type(exc).__name__,
        }
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }


def _live_systemd_checks(
    schedule: dict[str, Any],
    *,
    command_runner: CommandRunner,
) -> list[dict[str, Any]]:
    schedule_id = str(schedule.get("id") or "")
    timer = str(schedule.get("systemd_timer") or "")
    if _is_manual_timer(timer):
        return []
    enabled = command_runner(["systemctl", "is-enabled", timer])
    active = command_runner(["systemctl", "is-active", timer])
    return [
        {
            "id": "schedule.timer_enabled",
            "scheduleId": schedule_id,
            "status": "pass" if enabled.get("returncode") == 0 else "fail",
            "unit": timer,
            "stdout": str(enabled.get("stdout") or "")[:200],
            "stderr": str(enabled.get("stderr") or "")[:200],
            "reason": "" if enabled.get("returncode") == 0 else "timer is not enabled on this host",
        },
        {
            "id": "schedule.timer_active",
            "scheduleId": schedule_id,
            "status": "pass" if active.get("returncode") == 0 else "fail",
            "unit": timer,
            "stdout": str(active.get("stdout") or "")[:200],
            "stderr": str(active.get("stderr") or "")[:200],
            "reason": "" if active.get("returncode") == 0 else "timer is not active on this host",
        },
    ]


def run_autopilot_readiness(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    schedules_path: str | Path = "config/schedules.yaml",
    systemd_dir: str | Path = "systemd",
    schedule_ids: Sequence[str] | None = None,
    timestamp: str | None = None,
    check_systemd_runtime: bool = False,
    command_runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """Check that declarative schedules are wired to runnable production units.

    This is deliberately read-only. It verifies that the repo's schedule map can
    be followed from `config/schedules.yaml` to target contracts/scripts,
    systemd service/timer templates, and rendered portable units. Optional live
    systemd checks are explicit because they depend on the current host.
    """

    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    schedule_file = (repo / schedules_path).resolve() if not Path(schedules_path).is_absolute() else Path(schedules_path)
    systemd_source = (repo / systemd_dir).resolve() if not Path(systemd_dir).is_absolute() else Path(systemd_dir)
    created_at = timestamp or utc_now()

    checks: list[dict[str, Any]] = [
        {
            "id": "autopilot.schedule_file_exists",
            "status": "pass" if schedule_file.exists() else "fail",
            "path": str(schedule_file),
        },
        {
            "id": "autopilot.systemd_dir_exists",
            "status": "pass" if systemd_source.exists() else "fail",
            "path": str(systemd_source),
        },
    ]
    schedules: list[dict[str, Any]] = []
    rendered_names: set[str] | None = None
    requested_schedule_ids = [str(item) for item in schedule_ids or [] if str(item).strip()]
    if schedule_file.exists():
        schedules = _load_schedules(schedule_file)
    if requested_schedule_ids:
        wanted = set(requested_schedule_ids)
        schedules = [schedule for schedule in schedules if str(schedule.get("id") or "") in wanted]
        missing_requested = sorted(wanted - {str(schedule.get("id") or "") for schedule in schedules})
        for schedule_id in missing_requested:
            checks.append(
                {
                    "id": "autopilot.requested_schedule_exists",
                    "scheduleId": schedule_id,
                    "status": "fail",
                    "reason": "requested schedule id is not present in schedules file",
                }
            )
    if profile.capabilities.get("systemd_timers") and systemd_source.exists():
        with tempfile.TemporaryDirectory(prefix="getinfo-autopilot-systemd-") as tmp:
            try:
                rendered = render_systemd_units(profile, source_dir=systemd_source, output_dir=tmp)
                rendered_names = {str(item.get("name") or "") for item in rendered.get("units", [])}
                checks.append(
                    {
                        "id": "autopilot.systemd_render",
                        "status": "pass",
                        "renderedCount": len(rendered_names),
                    }
                )
            except Exception as exc:
                rendered_names = set()
                checks.append(
                    {
                        "id": "autopilot.systemd_render",
                        "status": "fail",
                        "errorType": type(exc).__name__,
                        "reason": str(exc),
                    }
                )
    else:
        checks.append(
            {
                "id": "autopilot.systemd_render",
                "status": "skipped",
                "reason": "runtime profile does not enable systemd_timers or systemd directory is missing",
            }
        )

    schedule_results: list[dict[str, Any]] = []
    runner = command_runner or _default_command_runner
    for schedule in schedules:
        schedule_checks = _base_schedule_checks(repo, schedule)
        schedule_checks.extend(_systemd_schedule_checks(repo, schedule, rendered_names=rendered_names))
        if check_systemd_runtime and profile.capabilities.get("systemd_timers"):
            schedule_checks.extend(_live_systemd_checks(schedule, command_runner=runner))
        schedule_results.append(
            {
                "id": str(schedule.get("id") or ""),
                "contract": str(schedule.get("contract") or ""),
                "systemdTimer": str(schedule.get("systemd_timer") or ""),
                "cadence": str(schedule.get("cadence") or ""),
                "mode": "manual" if _is_manual_timer(str(schedule.get("systemd_timer") or "")) else "automated",
                "status": _status(schedule_checks),
                "checks": schedule_checks,
            }
        )
        checks.extend(schedule_checks)

    automated_count = sum(1 for item in schedule_results if item.get("mode") == "automated")
    manual_count = sum(1 for item in schedule_results if item.get("mode") == "manual")
    failed = [check for check in checks if check.get("status") == "fail"]
    warnings = [check for check in checks if check.get("status") == "warn"]
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "health"
        / f"autopilot-readiness-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "scope": {
            "scheduleIds": requested_schedule_ids,
            "scopeId": requested_schedule_ids[0] if len(requested_schedule_ids) == 1 else "all_schedules",
        },
        "schedulesPath": str(schedule_file),
        "systemdDir": str(systemd_source),
        "checkSystemdRuntime": check_systemd_runtime,
        "summary": {
            "scheduleCount": len(schedule_results),
            "automatedCount": automated_count,
            "manualCount": manual_count,
            "failedCount": len(failed),
            "warningCount": len(warnings),
        },
        "checks": checks,
        "schedules": schedule_results,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
