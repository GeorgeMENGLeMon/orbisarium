from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence import experiment_executor
from getinfo.storage.sqlite_capsule import init_sqlite


def _database(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "executor.sqlite"
    init_sqlite(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def test_legacy_rows_are_classified_but_never_executed(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    connection.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES ('legacy-run', 'contract-run', NULL, 'topic-1', 'planned',
                'legacy_smoke', 'Legacy', ?, 'now', NULL, '{}')
        """,
        (
            json.dumps(
                {
                    "status": "passed",
                    "measurement_class": "research_outcome",
                    "benchmark_generated_from_live_evidence": True,
                }
            ),
        ),
    )
    connection.commit()

    result = experiment_executor.run_guarded_experiments(
        connection,
        run_id="contract-run",
        artifact_dir=tmp_path / "artifacts",
    )

    assert result["legacy_classifications"]["synthetic"] == 1
    assert result["legacy_classified_count"] == 1
    assert connection.execute(
        "SELECT status FROM experiment_runs WHERE id='legacy-run'"
    ).fetchone()[0] == "planned"
    assert connection.execute("SELECT COUNT(*) FROM experiment_decisions").fetchone()[0] == 0


def test_deprecated_executor_delegates_to_strict_lifecycle(
    tmp_path: Path,
    monkeypatch,
) -> None:
    connection = _database(tmp_path)
    calls: list[dict[str, object]] = []

    def fake_strict(conn, **kwargs):
        calls.append(kwargs)
        return {"status": "pass", "executed_count": 2}

    monkeypatch.setattr(
        experiment_executor,
        "run_strict_experiment_lifecycles",
        fake_strict,
    )

    result = experiment_executor.run_guarded_experiments(
        connection,
        run_id="strict-run",
        artifact_dir=tmp_path / "artifacts",
        limit=3,
        budget_points=2,
        topic_ids=("topic-1",),
    )

    assert result["executed_count"] == 2
    assert len(calls) == 1
    assert calls[0]["limit"] == 3
    assert calls[0]["topic_ids"] == ("topic-1",)
