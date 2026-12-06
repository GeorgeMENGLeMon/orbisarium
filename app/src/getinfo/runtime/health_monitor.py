from __future__ import annotations

import json
import os
import datetime as dt
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.autopilot import run_autopilot_readiness
from getinfo.runtime.doctor import run_runtime_doctor
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.repair_proposals import run_runtime_repair_proposals
from getinfo.runtime.storage_guard import collect_runtime_path_sizes, evaluate_storage_guard
from getinfo.utils import utc_now, write_json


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
    return str(value).lower() in {"1", "true", "yes", "on"}


def _http_check(
    check_id: str,
    url: str,
    *,
    opener,
) -> dict[str, Any]:
    request = urllib.request.Request(url, method="GET")
    try:
        with opener(request, timeout=5) as response:
            body = response.read(1)
            status = int(getattr(response, "status", 200))
        if status != 200 or not body:
            raise RuntimeError(f"HTTP {status} with empty response={not bool(body)}")
    except Exception as exc:
        return {
            "id": check_id,
            "status": "fail",
            "reason": f"{exc.__class__.__name__}: {exc}",
        }
    return {"id": check_id, "status": "pass"}


def run_host_runtime_checks(
    profile,
    *,
    env: Mapping[str, str] | None = None,
    command_runner: CommandRunner | None = None,
    url_opener=None,
    disk_usage_fn=None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Probe live host surfaces that file-existence checks cannot validate."""

    values = dict(env or os.environ)
    runner = command_runner or _default_command_runner
    opener = url_opener or urllib.request.urlopen
    disk_usage = disk_usage_fn or shutil.disk_usage
    current = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    checks: list[dict[str, Any]] = []

    usage = disk_usage(profile.paths["home"])
    used_percent = 100.0 * usage.used / usage.total if usage.total else 100.0
    critical_percent = float(values.get("GETINFO_DISK_CRITICAL_PERCENT", "85"))
    checks.append(
        {
            "id": "host.disk_capacity",
            "status": "fail" if used_percent >= critical_percent else "pass",
            "usedPercent": round(used_percent, 2),
            "freeBytes": int(usage.free),
            "criticalPercent": critical_percent,
            "reason": (
                f"runtime volume is {used_percent:.2f}% used"
                if used_percent >= critical_percent
                else ""
            ),
        }
    )

    if _enabled(values, "GETINFO_ENABLE_STORAGE_GUARD", default=False):
        storage = evaluate_storage_guard(
            profile.paths["home"],
            env=values,
            disk_usage_fn=disk_usage,
            command_runner=runner,
            path_sizes=collect_runtime_path_sizes(profile.paths["home"]),
        )
        checks.extend(storage.get("checks", []))

    require_postgres = _enabled(
        values,
        "GETINFO_REQUIRE_POSTGRES",
        default=bool(profile.database_url),
    )
    if require_postgres:
        if not profile.database_url:
            checks.append(
                {
                    "id": "host.postgres_ready",
                    "status": "fail",
                    "reason": "PostgreSQL is required but GETINFO_DATABASE_URL is missing",
                }
            )
        else:
            ready = runner(["pg_isready", "-d", profile.database_url])
            checks.append(
                {
                    "id": "host.postgres_ready",
                    "status": "pass" if ready.get("returncode") == 0 else "fail",
                    "reason": "" if ready.get("returncode") == 0 else "PostgreSQL did not accept connections",
                }
            )
    else:
        checks.append({"id": "host.postgres_ready", "status": "skipped"})

    if profile.capabilities.get("systemd_timers"):
        failed_units = runner(["systemctl", "--failed", "--no-legend", "--plain"])
        relevant = [
            line.strip()
            for line in str(failed_units.get("stdout") or "").splitlines()
            if "getinfo-" in line
        ]
        checks.append(
            {
                "id": "host.systemd_failed_units",
                "status": "fail" if failed_units.get("returncode") != 0 or relevant else "pass",
                "failedUnitCount": len(relevant),
                "reason": "GetInformation has failed systemd units" if relevant else "",
            }
        )
    else:
        checks.append({"id": "host.systemd_failed_units", "status": "skipped"})

    require_webui = _enabled(values, "GETINFO_REQUIRE_WEBUI", default=True)
    if require_webui:
        base = values.get("GETINFO_WEBUI_URL", "http://127.0.0.1:8765").rstrip("/")
        checks.append(_http_check("host.webui_root", f"{base}/", opener=opener))
        checks.append(_http_check("host.webui_healthz", f"{base}/healthz", opener=opener))
    else:
        checks.extend(
            [
                {"id": "host.webui_root", "status": "skipped"},
                {"id": "host.webui_healthz", "status": "skipped"},
            ]
        )

    backup_root = profile.paths["backups"] / "runtime-bundles"
    bundles = sorted(
        (path for path in backup_root.glob("getinformation-runtime-*.tar.gz") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    max_age = float(values.get("GETINFO_BACKUP_MAX_AGE_HOURS", "36"))
    age_hours = (
        (current - dt.datetime.fromtimestamp(bundles[0].stat().st_mtime, tz=dt.UTC)).total_seconds()
        / 3600
        if bundles
        else None
    )
    backup_ok = bool(bundles) and age_hours is not None and age_hours <= max_age
    checks.append(
        {
            "id": "host.backup_freshness",
            "status": "pass" if backup_ok else "fail",
            "ageHours": round(age_hours, 2) if age_hours is not None else None,
            "maxAgeHours": max_age,
            "reason": "" if backup_ok else "no recent runtime recovery bundle",
        }
    )
    return {
        "status": "fail" if any(check["status"] == "fail" for check in checks) else "pass",
        "checks": checks,
    }


def _health_timestamp(timestamp: str | None = None) -> str:
    value = (timestamp or utc_now()).strip()
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z")


def _failed_checks(*reports: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "id": str(check.get("id", "")),
            "reason": str(check.get("reason") or check.get("error") or ""),
            "path": str(check.get("path") or ""),
        }
        for report in reports
        for check in report.get("checks", [])
        if check.get("status") == "fail"
    ]


def _failure_signature(status: str, failed: list[dict[str, str]]) -> str:
    rows = [f"{check['id']}::{check['reason']}::{check['path']}" for check in failed]
    return status + "||" + "||".join(sorted(rows))


def _read_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _parse_timestamp(value: str | None) -> dt.datetime:
    if not value:
        return dt.datetime.now(dt.UTC)
    normalized = value.replace("Z", "+00:00")
    parsed = dt.datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _cooldown_active(*, now: dt.datetime, last_notified_at: str | None, cooldown_seconds: int) -> bool:
    if not last_notified_at or cooldown_seconds <= 0:
        return False
    try:
        last = _parse_timestamp(last_notified_at)
    except Exception:
        return False
    return (now - last).total_seconds() < cooldown_seconds


def _feishu_text(status: str, failed: list[dict[str, str]], artifact_path: Path) -> str:
    if status == "pass":
        return f"GetInformation runtime health passed.\nArtifact: {artifact_path}"
    lines = [
        "GetInformation runtime health failed.",
        f"Failed checks: {len(failed)}",
    ]
    for check in failed[:12]:
        reason = f" - {check['reason']}" if check["reason"] else ""
        lines.append(f"- {check['id']}{reason}")
    if len(failed) > 12:
        lines.append(f"- ... {len(failed) - 12} more")
    lines.append(f"Artifact: {artifact_path}")
    return "\n".join(lines)


def _notify_feishu(webhook_url: str | None, *, status: str, failed: list[dict[str, str]], artifact_path: Path) -> dict[str, Any]:
    if status == "pass":
        return {"status": "skipped_pass"}
    if not webhook_url:
        return {"status": "skipped_no_webhook"}
    body = {
        "msg_type": "text",
        "content": {
            "text": _feishu_text(status, failed, artifact_path),
        },
    }
    request = urllib.request.Request(
        webhook_url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            response_body = response.read().decode("utf-8", errors="replace")
    except Exception as exc:  # pragma: no cover - network shape is environment-dependent
        return {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
    return {"status": "sent", "response": response_body[:500]}


def run_runtime_health_monitor(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_health: bool = True,
    include_autopilot: bool = True,
    check_systemd_runtime: bool = False,
    check_host_runtime: bool = False,
    include_repair_proposals: bool = True,
    webhook_url: str | None = None,
    timestamp: str | None = None,
    cooldown_seconds: int = 6 * 60 * 60,
    force_notify: bool = False,
) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    doctor = run_runtime_doctor(
        profile_name=profile.name,
        env=env,
        repo_root=repo_root or profile.paths["repo"],
        include_health=include_health,
    )
    if include_autopilot:
        autopilot = run_autopilot_readiness(
            profile_name=profile.name,
            env=env,
            repo_root=repo_root or profile.paths["repo"],
            timestamp=timestamp,
            check_systemd_runtime=check_systemd_runtime,
        )
    else:
        autopilot = {
            "status": "skipped",
            "checks": [
                {
                    "id": "autopilot.readiness",
                    "status": "skipped",
                    "reason": "include_autopilot is false",
                }
            ],
        }
    host_runtime = (
        run_host_runtime_checks(profile, env=env)
        if check_host_runtime
        else {
            "status": "skipped",
            "checks": [
                {
                    "id": "host.runtime",
                    "status": "skipped",
                    "reason": "check_host_runtime is false",
                }
            ],
        }
    )
    failed = _failed_checks(doctor, autopilot, host_runtime)
    stamp = _health_timestamp(timestamp)
    artifact_dir = profile.paths["home"] / "artifacts" / "health"
    artifact_path = artifact_dir / f"health-{stamp}.json"
    state_path = artifact_dir / "health-monitor-state.json"
    resolved_webhook = webhook_url
    if resolved_webhook is None:
        resolved_webhook = (env or os.environ).get("FEISHU_WEBHOOK_URL")
    status = (
        "fail"
        if doctor.get("status") == "fail"
        or autopilot.get("status") == "fail"
        or host_runtime.get("status") == "fail"
        else "pass"
    )
    now = _parse_timestamp(timestamp)
    signature = _failure_signature(status, failed)
    state = _read_state(state_path)
    if (
        status != "pass"
        and not force_notify
        and state.get("last_failure_signature") == signature
        and _cooldown_active(
            now=now,
            last_notified_at=state.get("last_failure_notified_at"),
            cooldown_seconds=cooldown_seconds,
        )
    ):
        notification = {
            "status": "skipped_cooldown",
            "state_path": str(state_path),
            "cooldown_seconds": cooldown_seconds,
            "last_notified_at": state.get("last_failure_notified_at", ""),
        }
    else:
        notification = _notify_feishu(
            resolved_webhook,
            status=status,
            failed=failed,
            artifact_path=artifact_path,
        )
    if status == "pass":
        write_json(
            state_path,
            {
                "last_status": "pass",
                "last_checked_at": stamp,
                "last_health_artifact": str(artifact_path),
            },
        )
    elif notification.get("status") == "sent":
        write_json(
            state_path,
            {
                "last_status": status,
                "last_failure_signature": signature,
                "last_failure_notified_at": timestamp or now.isoformat(),
                "last_checked_at": stamp,
                "last_health_artifact": str(artifact_path),
            },
        )
    result = {
        "status": status,
        "profile": profile.name,
        "include_health": include_health,
        "include_autopilot": include_autopilot,
        "check_systemd_runtime": check_systemd_runtime,
        "check_host_runtime": check_host_runtime,
        "include_repair_proposals": include_repair_proposals,
        "timestamp": stamp,
        "artifact_path": str(artifact_path),
        "state_path": str(state_path),
        "failedChecks": failed,
        "notification": notification,
        "doctor": doctor,
        "autopilot": autopilot,
        "hostRuntime": host_runtime,
    }
    if include_repair_proposals and status == "fail":
        result["repairProposals"] = run_runtime_repair_proposals(
            profile_name=profile.name,
            env=env,
            repo_root=repo_root or profile.paths["repo"],
            health_payload=result,
            autopilot_payload=autopilot,
            source_artifact_path=artifact_path,
            timestamp=timestamp or now.isoformat(),
        )
    else:
        result["repairProposals"] = {
            "status": "skipped_pass" if status == "pass" else "skipped_disabled",
            "proposalCount": 0,
            "proposals": [],
        }
    write_json(artifact_path, result)
    return result
