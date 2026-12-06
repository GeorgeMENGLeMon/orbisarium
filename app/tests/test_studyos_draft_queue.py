from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.studyos.draft_queue import export_reports_to_studyos, studyos_export_summary


def test_export_reports_to_studyos_writes_private_draft_and_queue_row(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    report_path = report_dir / "daily.md"
    report_path.write_text("# Daily\n\nA private research brief.\n", encoding="utf-8")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    draft_root = tmp_path / "StudyOS" / "_Inbox" / "GetInformation"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type, size_bytes, created_at, raw_json)
            VALUES ('artifact_md', 'run_1', NULL, 'markdown_report', ?, NULL, 'text/markdown', 1, '2026-06-15T00:00:00Z', '{}')
            """,
            (str(report_path),),
        )
        conn.execute(
            """
            INSERT INTO report_outputs
              (id, run_id, product_id, title, status, markdown_artifact_id, html_artifact_id,
               source_event_ids_json, target_channels_json, quality_report_id, created_at, updated_at, raw_json)
            VALUES ('report_1', 'run_1', 'ai_daily_brief_obsidian_private', 'Private Daily', 'rendered',
                    'artifact_md', NULL, ?, ?, NULL, '2026-06-15T00:00:00Z', '2026-06-15T00:00:00Z', ?)
            """,
            (
                json.dumps(["norm_1"]),
                json.dumps(["studyos_export", "webui"]),
                json.dumps({"file_name": "daily.md"}),
            ),
        )
        result = export_reports_to_studyos(
            conn,
            run_id="run_1",
            artifact_dir=artifact_dir,
            draft_root=draft_root,
        )
        assert result["status"] == "pass"
        assert result["exported_count"] == 1
        exported_path = Path(result["exported"][0]["target_path"])
        text = exported_path.read_text(encoding="utf-8")
        assert "source: getinformation" in text
        assert "source_run_id: run_1" in text
        assert "privacy_scope: private" in text
        assert "# Daily" in text
        row = conn.execute("SELECT status, target_path FROM studyos_exports WHERE report_output_id='report_1'").fetchone()
        assert tuple(row) == ("exported", str(exported_path))
        summary = studyos_export_summary(db_path)
        assert summary["counts"]["exported"] == 1
        assert summary["items"][0]["productId"] == "ai_daily_brief_obsidian_private"
