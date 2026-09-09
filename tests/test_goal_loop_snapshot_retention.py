from __future__ import annotations

import json
from pathlib import Path

from getinfo.runtime.goal_loop import run_goal_loop_status


def _write_config(repo: Path, *, snapshot_interval_seconds: int = 3600) -> Path:
    config = {
        "goal_id": "snapshot_retention_test",
        "snapshot_interval_seconds": snapshot_interval_seconds,
        "dimensions": [
            {
                "id": "research_runtime",
                "label": "Research Runtime",
                "target_status": "implemented",
                "phase_gates": {
                    "scaffolded": [
                        {
                            "id": "readme",
                            "kind": "path_exists",
                            "path": "README.md",
                        }
                    ],
                    "implemented": [
                        {
                            "id": "runtime",
                            "kind": "path_exists",
                            "path": "runtime.ready",
                        }
                    ],
                },
            }
        ],
    }
    path = repo / "config" / "goal-loop.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def _historical_files(repo: Path, pattern: str) -> list[Path]:
    return sorted((repo / "artifacts" / "goals").glob(f"20??-??-??/{pattern}"))


def test_unchanged_goal_state_updates_latest_without_minting_another_snapshot(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ready\n", encoding="utf-8")
    config_path = _write_config(repo)

    first = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T01:00:00Z",
    )
    second = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T01:05:00Z",
    )

    assert first["snapshot"]["written"] is True
    assert second["snapshot"] == {
        "written": False,
        "reason": "unchanged_within_interval",
        "interval_seconds": 3600,
    }
    assert second["artifact_paths"]["progress"] == first["artifact_paths"]["progress"]
    assert second["artifact_paths"]["scoreboard"] == first["artifact_paths"]["scoreboard"]
    assert len(_historical_files(repo, "progress-*.json")) == 1
    assert len(_historical_files(repo, "scoreboard-*.md")) == 1

    latest = json.loads(
        (repo / "artifacts" / "goals" / "latest" / "progress.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest["createdAt"] == "2026-07-26T01:05:00Z"
    assert latest["snapshot"]["written"] is False


def test_changed_goal_state_writes_a_new_historical_snapshot(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ready\n", encoding="utf-8")
    config_path = _write_config(repo)
    run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T01:00:00Z",
    )

    (repo / "runtime.ready").write_text("implemented\n", encoding="utf-8")
    changed = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T01:05:00Z",
    )

    assert changed["snapshot"]["written"] is True
    assert changed["snapshot"]["reason"] == "state_changed"
    assert len(_historical_files(repo, "progress-*.json")) == 2
    assert len(_historical_files(repo, "scoreboard-*.md")) == 2


def test_unchanged_goal_state_writes_periodic_checkpoint_after_interval(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ready\n", encoding="utf-8")
    config_path = _write_config(repo, snapshot_interval_seconds=3600)
    run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T01:00:00Z",
    )

    checkpoint = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-07-26T02:00:00Z",
    )

    assert checkpoint["snapshot"] == {
        "written": True,
        "reason": "periodic_checkpoint",
        "interval_seconds": 3600,
    }
    assert len(_historical_files(repo, "progress-*.json")) == 2
    assert len(_historical_files(repo, "scoreboard-*.md")) == 2


def test_goal_snapshots_use_external_runtime_home_for_immutable_release(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo = tmp_path / "release"
    home = tmp_path / "runtime-home"
    repo.mkdir()
    home.mkdir()
    (repo / "README.md").write_text("ready\n", encoding="utf-8")
    config_path = _write_config(repo)
    monkeypatch.setenv("GETINFO_HOME", str(home))

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-08-09T01:00:00Z",
    )

    goals_root = home / "artifacts" / "goals"
    assert Path(result["artifact_paths"]["progress"]).is_relative_to(goals_root)
    assert (goals_root / "latest" / "progress.json").exists()
    assert not (repo / "artifacts").exists()
