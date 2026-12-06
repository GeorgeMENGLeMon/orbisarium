from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.report_promotion_acceptance import run_report_promotion_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite


def test_report_promotion_acceptance_passes_with_gate_sqlite_and_reports(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GETINFO_HOME", str(tmp_path))
    monkeypatch.setenv("GETINFO_REPO", str(Path.cwd()))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(tmp_path / "artifacts" / "runs"))
    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(tmp_path / "artifacts" / "reports"))
    run_dir = tmp_path / "artifacts" / "runs" / "2026-06-16" / "daily_heavy_test"
    run_dir.mkdir(parents=True)
    gate = {
        "status": "pass",
        "summary": {
            "analysisReadySignalCount": 3,
            "promotedSignalEventCount": 3,
            "outputCount": 3,
            "repairTaskCount": 1,
        },
    }
    (run_dir / "report-promotion-gate.json").write_text(json.dumps(gate), encoding="utf-8")
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        for idx in range(3):
            conn.execute(
                "INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json) VALUES (?, ?, 'daily_brief', 80, ?)",
                (
                    f"sig_report_{idx}",
                    f"norm_{idx}",
                    json.dumps({"promoted_by": "report-promotion-gate-v1"}),
                ),
            )
        conn.execute(
            "INSERT INTO quality_reports (id, run_id, status, report_json, created_at) VALUES ('quality_1', 'daily_heavy_test', 'pass', '{}', '2026-06-16T00:00:00Z')"
        )
        for idx, product_id in enumerate(["ai_daily_brief_obsidian_private", "research_brief", "ai_daily_brief_en"]):
            conn.execute(
                """
                INSERT INTO report_outputs
                  (id, run_id, product_id, title, status, markdown_artifact_id, html_artifact_id,
                   source_event_ids_json, target_channels_json, quality_report_id, created_at, updated_at, raw_json)
                VALUES (?, 'daily_heavy_test', ?, ?, 'rendered', NULL, NULL, '[]', '[]', NULL,
                        '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z', '{}')
                """,
                (f"report_{idx}", product_id, product_id),
            )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_1', 'topic_agent_runtime', NULL, 'expert_lens_depth_repair', 'queued', 'p1', 'public',
                    'query', 'repair', '{}', '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z')
            """
        )
        conn.commit()
    report_dir = tmp_path / "artifacts" / "reports" / "2026-06-16"
    report_dir.mkdir(parents=True)
    for name in ["ai-daily-brief.obsidian-private.zh.md", "research-brief.zh.md", "ai-daily-brief.en.md"]:
        (report_dir / name).write_text("# Report\n\n" + ("content\n" * 100), encoding="utf-8")

    result = run_report_promotion_acceptance(profile_name="local_dev", run_id="daily_heavy_test", min_signals=3, min_report_bytes=100)

    assert result["status"] == "pass"
    assert result["summary"]["analysisReadySignalCount"] == 3
    assert result["summary"]["promotedSignalEventCount"] == 3
    assert Path(result["artifactPath"]).exists()
