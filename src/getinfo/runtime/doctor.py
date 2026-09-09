from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.runtime.systemd import render_systemd_units


REQUIRED_CONTRACTS = {
    "contracts.daily_heavy": "contracts/daily-heavy-intelligence.yaml",
    "contracts.opportunity_watch": "contracts/opportunity-watch.yaml",
    "contracts.exploration_backlog": "contracts/exploration-backlog.yaml",
    "contracts.experiment_workbench": "contracts/experiment-workbench.yaml",
    "contracts.failed_run_repair": "contracts/failed-run-repair.yaml",
}

REQUIRED_SCRIPTS = {
    "scripts.run_contract": "scripts/run_contract.py",
    "scripts.run_webui": "scripts/run_webui.py",
    "scripts.bootstrap_local_postgres": "scripts/bootstrap_local_postgres.py",
    "scripts.backup_runtime": "scripts/backup_runtime.py",
    "scripts.restore_runtime": "scripts/restore_runtime.py",
    "scripts.install_systemd_units": "scripts/install_systemd_units.py",
    "scripts.runtime_readiness": "scripts/runtime_readiness.py",
    "scripts.azure_student_cost_guard": "scripts/azure_student_cost_guard.py",
    "scripts.azure_ssh_diagnostics": "scripts/azure_ssh_diagnostics.py",
    "scripts.generate_atlas_handoff": "scripts/generate_atlas_handoff.py",
    "scripts.runtime_secrets_inventory": "scripts/runtime_secrets_inventory.py",
    "scripts.runtime_health_monitor": "scripts/runtime_health_monitor.py",
    "scripts.autopilot_readiness": "scripts/autopilot_readiness.py",
    "scripts.runtime_repair_proposals": "scripts/runtime_repair_proposals.py",
    "scripts.notify_latest_report": "scripts/notify_latest_report.py",
    "scripts.post_deploy_smoke": "scripts/post_deploy_smoke.py",
    "scripts.deployment_acceptance": "scripts/deployment_acceptance.py",
    "scripts.vps_acceptance": "scripts/vps_acceptance.py",
    "scripts.remote_vps_bootstrap": "scripts/remote_vps_bootstrap.py",
    "scripts.remote_vps_acceptance": "scripts/remote_vps_acceptance.py",
    "scripts.remote_vps_deploy": "scripts/remote_vps_deploy.py",
    "scripts.remote_vps_probe": "scripts/remote_vps_probe.py",
    "scripts.document_grounding_acceptance": "scripts/document_grounding_acceptance.py",
    "scripts.research_invention_acceptance": "scripts/research_invention_acceptance.py",
    "scripts.expert_lens_acceptance": "scripts/expert_lens_acceptance.py",
    "scripts.ai_provider_handoff": "scripts/ai_provider_handoff.py",
    "scripts.experiment_loop_acceptance": "scripts/experiment_loop_acceptance.py",
    "scripts.webui_remote_acceptance": "scripts/webui_remote_acceptance.py",
    "scripts.goal_loop_status": "scripts/goal_loop_status.py",
}

REQUIRED_SYSTEMD = {
    "systemd.webui_service": "systemd/getinfo-webui.service",
    "systemd.rapid_timer": "systemd/getinfo-rapid.timer",
    "systemd.daily_heavy_service": "systemd/getinfo-daily-heavy.service",
    "systemd.daily_heavy_timer": "systemd/getinfo-daily-heavy.timer",
    "systemd.exploration_service": "systemd/getinfo-exploration.service",
    "systemd.exploration_timer": "systemd/getinfo-exploration.timer",
    "systemd.experiments_service": "systemd/getinfo-experiments.service",
    "systemd.experiments_timer": "systemd/getinfo-experiments.timer",
    "systemd.backup_service": "systemd/getinfo-backup.service",
    "systemd.backup_timer": "systemd/getinfo-backup.timer",
    "systemd.report_push_service": "systemd/getinfo-report-push.service",
    "systemd.report_push_timer": "systemd/getinfo-report-push.timer",
    "systemd.opportunity_watch_service": "systemd/getinfo-opportunity-watch.service",
    "systemd.opportunity_watch_timer": "systemd/getinfo-opportunity-watch.timer",
}


def _check_file(root: Path, check_id: str, rel_path: str) -> dict[str, Any]:
    path = root / rel_path
    return {
        "id": check_id,
        "status": "pass" if path.exists() else "fail",
        "path": str(path),
    }


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check["status"] == "fail" for check in checks) else "pass"


def _check_runtime_state(profile) -> dict[str, Any]:
    path = runtime_state_db_path(profile)
    if profile.capabilities.get("systemd_timers", False) and path is None:
        return {"id": "runtime_state.configured", "status": "fail", "reason": "systemd profile needs runtime state DB"}
    return {
        "id": "runtime_state.configured",
        "status": "pass",
        "path": str(path) if path is not None else "",
    }


def _check_safe_env(profile) -> dict[str, Any]:
    safe_env = profile.safe_env()
    forbidden = sorted({"GETINFO_DATABASE_URL", "CPA_API_KEY", "CPA_BASE_URL"} & set(safe_env))
    return {
        "id": "profile.safe_env_no_secrets",
        "status": "fail" if forbidden else "pass",
        "forbidden_keys": forbidden,
    }


def _check_rendered_systemd(profile, repo: Path) -> list[dict[str, Any]]:
    if not profile.capabilities.get("systemd_timers", False):
        return [
            {
                "id": "systemd.render",
                "status": "skipped",
                "reason": "runtime profile does not enable systemd_timers",
            }
        ]
    checks: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="getinfo-doctor-systemd-") as tmp:
        try:
            render_systemd_units(profile, source_dir=repo / "systemd", output_dir=tmp)
        except Exception as exc:  # pragma: no cover - test asserts returned failure, not exception shape
            return [{"id": "systemd.render", "status": "fail", "error": str(exc)}]
        heavy = Path(tmp) / "getinfo-daily-heavy.service"
        backup = Path(tmp) / "getinfo-backup.service"
        combined = ""
        for path in [heavy, backup]:
            if path.exists():
                combined += path.read_text(encoding="utf-8")
        checks.append(
            {
                "id": "systemd.rendered_env_safe",
                "status": "fail" if "GETINFO_DATABASE_URL" in combined or "CPA_API_KEY" in combined else "pass",
            }
        )
        checks.append(
            {
                "id": "systemd.rendered_runtime_state",
                "status": "pass" if "GETINFO_RUNTIME_STATE_DB" in combined else "fail",
            }
        )
    return checks


def _latest_file(root: Path, pattern: str) -> Path | None:
    if not root.exists():
        return None
    matches = [path for path in root.rglob(pattern) if path.is_file()]
    if not matches:
        return None
    return max(matches, key=lambda path: path.stat().st_mtime)


def _check_existing_file(check_id: str, path: Path | None, *, reason: str) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"id": check_id, "status": "fail", "reason": reason}
    return {"id": check_id, "status": "pass", "path": str(path)}


def _check_remote_vps_probe(profile, env: Mapping[str, str] | None) -> dict[str, Any]:
    require_probe = str((env or {}).get("GETINFO_REQUIRE_REMOTE_VPS_PROBE") or "").lower() in {"1", "true", "yes", "on"}
    if not require_probe:
        return {
            "id": "health.remote_vps_probe",
            "status": "pass",
            "reason": "not required unless GETINFO_REQUIRE_REMOTE_VPS_PROBE=1",
        }
    path = _latest_file(profile.paths["home"] / "artifacts" / "deployment", "remote-vps-probe-*.json")
    if path is None:
        return {
            "id": "health.remote_vps_probe",
            "status": "fail",
            "reason": "no live remote-vps-probe artifact found",
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "id": "health.remote_vps_probe",
            "status": "fail",
            "path": str(path),
            "reason": f"invalid remote probe JSON: {exc.__class__.__name__}",
        }
    status = str(payload.get("status") or "")
    returncode = payload.get("returncode")
    if status == "pass" and returncode == 0:
        return {
            "id": "health.remote_vps_probe",
            "status": "pass",
            "path": str(path),
            "host": str(payload.get("host") or ""),
        }
    reason = str(payload.get("stderrTail") or payload.get("stdoutTail") or "remote probe did not pass").strip()
    return {
        "id": "health.remote_vps_probe",
        "status": "fail",
        "path": str(path),
        "reason": reason[:500],
        "returncode": returncode,
    }


def _check_runtime_health(profile, env: Mapping[str, str] | None) -> list[dict[str, Any]]:
    state_path = runtime_state_db_path(profile)
    report = _latest_file(profile.paths["reports"], "*.md") or _latest_file(profile.paths["reports"], "*.html")
    return [
        _check_existing_file(
            "health.runtime_state_exists",
            state_path,
            reason="runtime state DB has not been created yet",
        ),
        _check_existing_file(
            "health.latest_run_trace",
            _latest_file(profile.paths["artifacts"], "trace.jsonl"),
            reason="no run trace found under artifact root",
        ),
        _check_existing_file(
            "health.latest_run_capsule",
            _latest_file(profile.paths["artifacts"], "run.sqlite"),
            reason="no run.sqlite capsule found under artifact root",
        ),
        _check_existing_file(
            "health.latest_report",
            report,
            reason="no Markdown or HTML report found under report root",
        ),
        _check_existing_file(
            "health.latest_backup_bundle",
            _latest_file(profile.paths["backups"] / "runtime-bundles", "getinformation-runtime-*.tar.gz"),
            reason="no portable runtime backup bundle found",
        ),
        _check_remote_vps_probe(profile, env),
    ]


def run_runtime_doctor(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_health: bool = False,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    checks: list[dict[str, Any]] = [
        {
            "id": "profile.resolved",
            "status": "pass",
            "profile": profile.name,
            "home": str(profile.paths["home"]),
            "repo": str(profile.paths["repo"]),
        }
    ]
    for check_id, rel_path in {**REQUIRED_CONTRACTS, **REQUIRED_SCRIPTS, **REQUIRED_SYSTEMD}.items():
        checks.append(_check_file(repo, check_id, rel_path))
    checks.append(_check_runtime_state(profile))
    checks.append(_check_safe_env(profile))
    checks.extend(_check_rendered_systemd(profile, repo))
    if include_health:
        checks.extend(_check_runtime_health(profile, env))
    return {
        "status": _status(checks),
        "profile": profile.name,
        "include_health": include_health,
        "checks": checks,
    }
