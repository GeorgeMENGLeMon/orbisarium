from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.repair_proposals import run_runtime_repair_proposals
from getinfo.storage.sqlite_capsule import init_sqlite


def test_runtime_repair_proposals_write_artifact_and_promotion_note(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    db = runtime / "data" / "runtime.sqlite"
    init_sqlite(db)
    health = {
        "status": "fail",
        "failedChecks": [
            {"id": "health.latest_report", "reason": "no Markdown or HTML report found"},
        ],
    }
    autopilot = {
        "status": "fail",
        "summary": {"automatedCount": 11, "failedCount": 1, "manualCount": 3, "scheduleCount": 14},
        "checks": [
            {
                "id": "schedule.service_references_target",
                "status": "fail",
                "scheduleId": "daily_heavy_intelligence",
                "reason": "service points to another contract",
            }
        ],
        "schedules": [
            {
                "id": "daily_heavy_intelligence",
                "contract": "contracts/daily-heavy-intelligence.yaml",
                "systemdTimer": "getinfo-daily-heavy.timer",
                "status": "fail",
                "checks": [
                    {
                        "id": "schedule.service_references_target",
                        "status": "fail",
                        "reason": "service does not execute configured target",
                    }
                ],
            }
        ],
    }

    result = run_runtime_repair_proposals(
        profile_name="vps_public",
        repo_root=repo,
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RUNTIME_STATE_DB": str(db),
        },
        health_payload=health,
        autopilot_payload=autopilot,
        source_artifact_path=runtime / "artifacts" / "health" / "health-fail.json",
        timestamp="2026-06-16T10:11:12Z",
    )

    assert result["status"] == "proposal_created"
    assert result["proposalCount"] == 1
    proposal_path = Path(result["proposals"][0]["path"])
    proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
    assert proposal["status"] == "proposal"
    assert proposal["targetType"] == "runtime_ops_repair"
    assert proposal["requiresHumanApproval"] is True
    assert proposal["productionMutationAllowed"] is False
    assert "modify_secrets" in proposal["forbiddenActions"]
    assert "schedule.service_references_target" in proposal["failureSummary"]["failedCheckIds"]
    assert any("service ExecStart" in step for step in proposal["repairPlan"])
    with sqlite3.connect(db) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type='runtime_ops_repair'"
        ).fetchone()[0]
    assert count == 1


def test_runtime_repair_proposals_skip_when_no_failures(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    result = run_runtime_repair_proposals(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        health_payload={"status": "pass", "failedChecks": []},
        autopilot_payload={"status": "pass", "checks": []},
    )

    assert result["status"] == "skipped_no_failures"
    assert not (runtime / "artifacts" / "evolution" / "runtime-repairs").exists()
