from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from getinfo.reporting.source_health import build_source_health_summary


def _connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE sources (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          type TEXT NOT NULL,
          platform TEXT,
          status TEXT NOT NULL,
          tier INTEGER,
          collector TEXT
        );
        CREATE TABLE source_health (
          source_id TEXT PRIMARY KEY,
          success_count INTEGER NOT NULL DEFAULT 0,
          failure_count INTEGER NOT NULL DEFAULT 0,
          last_status TEXT,
          last_run_id TEXT,
          updated_at TEXT
        );
        """
    )
    return conn


def test_source_health_summary_fails_closed_without_observed_sources(
    tmp_path: Path,
) -> None:
    with _connection() as conn:
        result = build_source_health_summary(
            conn,
            artifact_dir=tmp_path / "runs" / "2026-08-15" / "run-empty",
            project_root=tmp_path,
            report_root=tmp_path / "reports",
            run_id="run-empty",
        )

    assert result["status"] == "partial_quality_failure"
    assert result["source_count"] == 0
    assert result["observed_source_count"] == 0
    assert "source_registry_empty" in result["quality_issues"]


def test_source_health_summary_returns_integrity_receipts_for_real_health_data(
    tmp_path: Path,
) -> None:
    with _connection() as conn:
        conn.execute(
            "INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("source-a", "Source A", "official", "web", "active", 1, "official"),
        )
        conn.execute(
            "INSERT INTO source_health VALUES (?, ?, ?, ?, ?, ?)",
            ("source-a", 3, 1, "pass", "run-previous", "2026-08-15T00:00:00Z"),
        )
        result = build_source_health_summary(
            conn,
            artifact_dir=tmp_path / "runs" / "2026-08-15" / "run-real",
            project_root=tmp_path,
            report_root=tmp_path / "reports",
            run_id="run-real",
        )

    assert result["status"] == "pass"
    assert result["observed_source_count"] == 1
    assert result["successful_source_count"] == 1
    assert len(result["output_files"]) == 2
    for receipt in result["output_files"]:
        path = Path(receipt["path"])
        content = path.read_bytes()
        assert receipt["size_bytes"] == len(content)
        assert receipt["content_sha256"] == hashlib.sha256(content).hexdigest()

