from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.collectors.target_radar import collect_target_radar_public_sources
from getinfo.intelligence.target_radar import sync_target_radar_registry
from getinfo.storage.sqlite_capsule import init_sqlite


def test_target_radar_public_collector_limits_each_lane_to_governed_targets(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    database = init_sqlite(tmp_path / "target-radar.sqlite")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    sync_target_radar_registry(connection, repo_root=repo_root)
    calls: dict[str, object] = {}

    def fake_x(
        conn,
        *,
        artifact_dir,
        source_types,
        source_ids,
        limit_per_source,
        dry_run,
    ):
        calls["x"] = (source_types, source_ids, limit_per_source, dry_run)
        return {"status": "pass", "source_count": len(source_ids), "event_count": 17}

    def fake_coverage(
        conn,
        *,
        artifact_dir,
        source_types,
        source_ids,
        limit_per_source,
        dry_run,
        run_id,
    ):
        calls["coverage"] = (source_types, source_ids, limit_per_source, dry_run, run_id)
        return {"status": "pass", "source_count": len(source_ids), "event_count": 22}

    def fake_papers(
        conn,
        *,
        artifact_dir,
        source_types,
        source_ids,
        default_max_results,
        dry_run,
    ):
        calls["papers"] = (source_types, source_ids, default_max_results, dry_run)
        return {"status": "pass", "source_count": len(source_ids), "event_count": 5}

    monkeypatch.setattr("getinfo.collectors.target_radar.collect_x_sources", fake_x)
    monkeypatch.setattr("getinfo.collectors.target_radar.collect_source_coverage", fake_coverage)
    monkeypatch.setattr("getinfo.collectors.target_radar.collect_paper_sources", fake_papers)

    result = collect_target_radar_public_sources(
        connection,
        artifact_dir=tmp_path / "artifacts",
        run_id="target-radar-run",
        limit_per_source=3,
        dry_run=False,
    )

    assert result["status"] == "pass"
    assert result["event_count"] == 44
    x_types, x_ids, x_limit, x_dry = calls["x"]
    assert x_types == ("personal_x",)
    assert len(x_ids) == 17
    assert all(source_id.startswith("src_x_") for source_id in x_ids)
    assert x_limit == 3
    assert x_dry is False
    coverage_types, coverage_ids, coverage_limit, coverage_dry, coverage_run = calls["coverage"]
    assert coverage_limit == 3
    assert coverage_dry is False
    assert coverage_run == "target-radar-run"
    assert "official_lab_research" in coverage_types
    assert "personal_blog" in coverage_types
    assert "src_sakana_ai_research" in coverage_ids
    assert "src_simonw_blog" in coverage_ids
    assert all(not source_id.startswith("src_x_") for source_id in coverage_ids)
    paper_types, paper_ids, paper_limit, paper_dry = calls["papers"]
    assert paper_limit == 3
    assert paper_dry is False
    assert "paper_index" in paper_types
    assert "src_shunyu_tau_bench_paper" in paper_ids
    connection.close()


def test_target_radar_public_collector_never_falls_back_to_all_sources(
    tmp_path: Path,
    monkeypatch,
) -> None:
    database = init_sqlite(tmp_path / "empty-target-radar.sqlite")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row

    def unexpected_call(*args, **kwargs):
        raise AssertionError("an empty Target Radar lane must not invoke a broad collector")

    monkeypatch.setattr("getinfo.collectors.target_radar.collect_x_sources", unexpected_call)
    monkeypatch.setattr(
        "getinfo.collectors.target_radar.collect_source_coverage", unexpected_call
    )
    monkeypatch.setattr(
        "getinfo.collectors.target_radar.collect_paper_sources", unexpected_call
    )

    result = collect_target_radar_public_sources(
        connection,
        artifact_dir=tmp_path / "artifacts",
        run_id="empty-target-radar-run",
        limit_per_source=3,
        dry_run=True,
    )

    assert result["status"] == "pass"
    assert result["target_source_count"] == 0
    assert result["event_count"] == 0
    assert result["failed_source_count"] == 0
    assert all(lane["status"] == "pass" for lane in result["lanes"].values())
    assert all(lane["source_count"] == 0 for lane in result["lanes"].values())
    assert all(lane["reason"] == "no_target_sources" for lane in result["lanes"].values())
    connection.close()
