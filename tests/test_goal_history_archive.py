from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from getinfo.runtime.goal_history import (
    GoalHistoryArchiveError,
    build_goal_history_archive,
    execute_goal_history_archive,
    verify_goal_history_archive,
)


def _seed_goal_history(repo: Path) -> None:
    for day, marker in (
        ("2026-07-10", "old-a"),
        ("2026-07-11", "old-b"),
        ("2026-07-12", "retained"),
    ):
        root = repo / "artifacts" / "goals" / day
        root.mkdir(parents=True)
        (root / f"progress-{marker}.json").write_text(
            json.dumps({"marker": marker}) + "\n",
            encoding="utf-8",
        )
        (root / f"scoreboard-{marker}.md").write_text(
            f"# {marker}\n",
            encoding="utf-8",
        )
    latest = repo / "artifacts" / "goals" / "latest"
    latest.mkdir(parents=True)
    (latest / "progress.json").write_text('{"marker":"latest"}\n', encoding="utf-8")
    (latest / "scoreboard.md").write_text("# latest\n", encoding="utf-8")


def test_goal_history_archive_is_verified_before_sources_are_removed(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    _seed_goal_history(repo)

    summary_path = build_goal_history_archive(
        repo_root=repo,
        output_dir=repo / "backups" / "goal-history",
        before_date=date(2026, 7, 12),
        timestamp="20260727T010203Z",
    )
    verification = verify_goal_history_archive(summary_path)

    assert verification["status"] == "pass"
    assert verification["fileCount"] == 4
    assert verification["sourceBytes"] > 0
    assert (repo / "artifacts/goals/2026-07-10").is_dir()
    assert (repo / "artifacts/goals/2026-07-11").is_dir()
    assert (repo / "artifacts/goals/2026-07-12").is_dir()
    assert (repo / "artifacts/goals/latest/progress.json").is_file()


def test_execute_goal_history_archive_removes_only_verified_old_date_directories(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    _seed_goal_history(repo)
    summary_path = build_goal_history_archive(
        repo_root=repo,
        output_dir=repo / "backups" / "goal-history",
        before_date=date(2026, 7, 12),
        timestamp="20260727T010203Z",
    )

    receipt = execute_goal_history_archive(summary_path)

    assert receipt["status"] == "pass"
    assert receipt["removedFileCount"] == 4
    assert receipt["reclaimedBytes"] > 0
    assert not (repo / "artifacts/goals/2026-07-10").exists()
    assert not (repo / "artifacts/goals/2026-07-11").exists()
    assert (repo / "artifacts/goals/2026-07-12").is_dir()
    assert (repo / "artifacts/goals/latest/progress.json").is_file()
    assert Path(receipt["archive"]).is_file()


def test_execute_goal_history_archive_fails_closed_when_source_changed(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    _seed_goal_history(repo)
    summary_path = build_goal_history_archive(
        repo_root=repo,
        output_dir=repo / "backups" / "goal-history",
        before_date=date(2026, 7, 12),
        timestamp="20260727T010203Z",
    )
    changed = repo / "artifacts/goals/2026-07-11/progress-old-b.json"
    changed.write_text('{"marker":"changed"}\n', encoding="utf-8")

    with pytest.raises(GoalHistoryArchiveError, match="source changed"):
        execute_goal_history_archive(summary_path)

    assert (repo / "artifacts/goals/2026-07-10").is_dir()
    assert (repo / "artifacts/goals/2026-07-11").is_dir()


def test_goal_history_archive_rejects_symlinks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _seed_goal_history(repo)
    external = tmp_path / "external.txt"
    external.write_text("outside\n", encoding="utf-8")
    (repo / "artifacts/goals/2026-07-10/link").symlink_to(external)

    with pytest.raises(GoalHistoryArchiveError, match="symlink"):
        build_goal_history_archive(
            repo_root=repo,
            output_dir=repo / "backups" / "goal-history",
            before_date=date(2026, 7, 12),
            timestamp="20260727T010203Z",
        )


def test_goal_history_archive_cli_executes_only_with_explicit_flag(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    _seed_goal_history(repo)
    script = Path(__file__).parents[1] / "scripts" / "archive_goal_history.py"
    command = [
        sys.executable,
        str(script),
        "--repo-root",
        str(repo),
        "--output-dir",
        str(repo / "backups" / "goal-history"),
        "--before-date",
        "2026-07-12",
        "--timestamp",
        "20260727T010203Z",
    ]

    planned = subprocess.run(command, text=True, capture_output=True, check=False)

    assert planned.returncode == 0, planned.stderr
    plan_payload = json.loads(planned.stdout)
    assert plan_payload["status"] == "pass"
    assert plan_payload["mode"] == "verified_archive_only"
    assert (repo / "artifacts/goals/2026-07-10").is_dir()

    executed = subprocess.run(
        [*command[:-1], "20260727T020304Z", "--execute"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert executed.returncode == 0, executed.stderr
    execution_payload = json.loads(executed.stdout)
    assert execution_payload["status"] == "pass"
    assert execution_payload["mode"] == "verified_archive_and_compact"
    assert not (repo / "artifacts/goals/2026-07-10").exists()
    assert (repo / "artifacts/goals/2026-07-12").is_dir()
