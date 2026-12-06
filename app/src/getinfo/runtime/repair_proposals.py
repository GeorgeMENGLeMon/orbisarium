from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _failed_checks(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for check in payload.get("checks", []):
        if isinstance(check, dict) and check.get("status") == "fail":
            rows.append(check)
    for check in payload.get("failedChecks", []):
        if isinstance(check, dict):
            item = dict(check)
            item.setdefault("status", "fail")
            rows.append(item)
    return rows


def _autopilot_failures(autopilot: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    checks = _failed_checks(autopilot)
    schedules: list[dict[str, Any]] = []
    for schedule in autopilot.get("schedules", []):
        if isinstance(schedule, dict) and schedule.get("status") == "fail":
            schedules.append(
                {
                    "id": str(schedule.get("id") or ""),
                    "contract": str(schedule.get("contract") or ""),
                    "systemdTimer": str(schedule.get("systemdTimer") or ""),
                    "cadence": str(schedule.get("cadence") or ""),
                    "failedChecks": [
                        {
                            "id": str(check.get("id") or ""),
                            "reason": str(check.get("reason") or check.get("error") or ""),
                            "path": str(check.get("path") or ""),
                            "unit": str(check.get("unit") or ""),
                        }
                        for check in schedule.get("checks", [])
                        if isinstance(check, dict) and check.get("status") == "fail"
                    ],
                }
            )
    return checks, schedules


def _repair_steps(failed_ids: set[str]) -> list[str]:
    steps: list[str] = []
    if any(item.startswith("schedule.") for item in failed_ids):
        steps.append("Inspect config/schedules.yaml and the matching systemd service/timer units.")
    if "schedule.target_exists" in failed_ids:
        steps.append("Restore the missing contract/script or update the schedule to a valid target after review.")
    if "schedule.service_references_target" in failed_ids:
        steps.append("Patch the service ExecStart so it executes the configured schedule target, then add a regression test.")
    if {"schedule.timer_unit_exists", "schedule.service_unit_exists"} & failed_ids:
        steps.append("Add the missing service/timer template and verify render_systemd_units includes it.")
    if {"schedule.timer_enabled", "schedule.timer_active"} & failed_ids:
        steps.append("Run scripts/install_systemd_units.py or systemctl enable --now after confirming rendered units are correct.")
    if any(item.startswith("health.latest_report") for item in failed_ids):
        steps.append("Run the report-producing contract and inspect report_outputs before treating daily output as healthy.")
    if any(item.startswith("health.latest_backup") for item in failed_ids):
        steps.append("Run scripts/backup_runtime.py and verify the portable runtime bundle is restorable.")
    if any(item.startswith("health.latest_run") for item in failed_ids):
        steps.append("Run a dry-run contract to produce trace.jsonl and run.sqlite, then inspect the failure boundary.")
    if any(item.startswith("path.") or "permission" in item.lower() for item in failed_ids):
        steps.append("Fix runtime artifact/data/log directory ownership for the service user; do not chmod secrets broadly.")
    if not steps:
        steps.append("Inspect the source health artifact, reproduce the failed check, add a focused regression test, and propose a patch.")
    steps.append("Leave provider activation, secret edits, source deletion, and deployment behind explicit human approval.")
    return steps


def _insert_promotion_note(
    *,
    db_path: Path | None,
    note_id: str,
    target_type: str,
    target_id: str,
    note_md: str,
    created_at: str,
) -> bool:
    if db_path is None or not db_path.exists():
        return False
    try:
        init_sqlite(db_path)
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
                VALUES (?, ?, ?, 'proposal', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  note_md=excluded.note_md,
                  created_at=excluded.created_at
                """,
                (note_id, target_type, target_id, note_md, created_at),
            )
            conn.commit()
    except sqlite3.Error:
        return False
    return True


def run_runtime_repair_proposals(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    health_payload: dict[str, Any] | None = None,
    autopilot_payload: dict[str, Any] | None = None,
    source_artifact_path: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Create proposal-first repair artifacts from runtime/autopilot failures."""

    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    health = health_payload or {}
    autopilot = autopilot_payload or {}
    health_failed = _failed_checks(health) if health.get("status") == "fail" else []
    autopilot_failed, failed_schedules = _autopilot_failures(autopilot) if autopilot.get("status") == "fail" else ([], [])
    all_failed = health_failed + autopilot_failed
    if not all_failed:
        return {
            "status": "skipped_no_failures",
            "createdAt": created_at,
            "proposalCount": 0,
            "proposals": [],
        }

    failed_ids = {str(item.get("id") or "") for item in all_failed}
    target_type = "autopilot_repair" if autopilot_failed and not health_failed else "runtime_health_repair"
    if autopilot_failed and health_failed:
        target_type = "runtime_ops_repair"
    signature = _digest(target_type, sorted(failed_ids), failed_schedules, source_artifact_path)
    proposal_id = f"{target_type}_{signature}"
    proposal = {
        "schemaVersion": 1,
        "status": "proposal",
        "targetType": target_type,
        "proposalId": proposal_id,
        "createdAt": created_at,
        "repo": str(repo),
        "profile": profile.name,
        "sourceArtifact": str(source_artifact_path or ""),
        "requiresHumanApproval": True,
        "activationAllowed": False,
        "productionMutationAllowed": False,
        "allowedActions": [
            "inspect_runtime_health_artifact",
            "inspect_autopilot_readiness_artifact",
            "create_patch_branch_or_proposal",
            "add_regression_test",
            "run_targeted_smoke",
        ],
        "forbiddenActions": [
            "modify_secrets",
            "activate_provider",
            "delete_sources",
            "deploy_without_review",
            "mark_failed_run_healthy_without_evidence",
        ],
        "failureSummary": {
            "failedCheckCount": len(all_failed),
            "failedCheckIds": sorted(failed_ids),
            "failedSchedules": failed_schedules,
            "healthStatus": str(health.get("status") or ""),
            "autopilotStatus": str(autopilot.get("status") or ""),
            "autopilotSummary": autopilot.get("summary") if isinstance(autopilot.get("summary"), dict) else {},
        },
        "repairPlan": _repair_steps(failed_ids),
        "evidence": {
            "healthFailedChecks": health_failed,
            "autopilotFailedChecks": autopilot_failed,
        },
    }
    out_dir = profile.paths["home"] / "artifacts" / "evolution" / "runtime-repairs"
    out_dir.mkdir(parents=True, exist_ok=True)
    proposal_path = out_dir / f"{proposal_id}.json"
    write_json(proposal_path, proposal)
    note_id = f"promotion_note_{_digest(proposal_id, created_at)}"
    note_written = _insert_promotion_note(
        db_path=runtime_state_db_path(profile),
        note_id=note_id,
        target_type=target_type,
        target_id=proposal_id,
        note_md=(
            f"## Runtime repair: {target_type}\n\n"
            f"Failed checks: `{', '.join(sorted(failed_ids))}`\n\n"
            f"Source artifact: `{source_artifact_path or ''}`\n\n"
            f"Proposal artifact: `{proposal_path}`\n\n"
            "This is proposal-first. Do not mutate secrets, providers, source status, or deployment without review."
        ),
        created_at=created_at,
    )
    return {
        "status": "proposal_created",
        "createdAt": created_at,
        "proposalCount": 1,
        "proposals": [
            {
                "proposalId": proposal_id,
                "targetType": target_type,
                "path": str(proposal_path),
                "failedCheckIds": sorted(failed_ids),
                "promotionNoteWritten": note_written,
            }
        ],
    }
