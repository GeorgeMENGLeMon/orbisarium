from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence import experiment_decision_loop
from getinfo.storage.sqlite_capsule import init_sqlite


def _database(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "decisions.sqlite"
    init_sqlite(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def test_legacy_decision_alias_cannot_decide_loose_json(tmp_path: Path) -> None:
    connection = _database(tmp_path)
    connection.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES ('legacy-run', 'contract-run', NULL, 'topic-1', 'executed_passed',
                'legacy_smoke', 'Legacy', ?, 'now', 'now', '{}')
        """,
        (
            json.dumps(
                {
                    "status": "passed",
                    "measurement_class": "research_outcome",
                    "raw_samples": [1.0],
                }
            ),
        ),
    )
    connection.commit()

    result = experiment_decision_loop.run_experiment_decision_loop(
        connection,
        run_id="contract-run",
        artifact_dir=tmp_path / "artifacts",
    )

    assert result["legacy_classifications"]["unverifiable"] == 1
    assert result["decision_count"] == 0
    assert connection.execute("SELECT COUNT(*) FROM experiment_decisions").fetchone()[0] == 0


def test_deprecated_decision_alias_delegates_to_strict_lifecycle(
    tmp_path: Path,
    monkeypatch,
) -> None:
    connection = _database(tmp_path)
    calls: list[dict[str, object]] = []

    def fake_strict(conn, **kwargs):
        calls.append(kwargs)
        return {"status": "pass", "decision_count": 1}

    monkeypatch.setattr(
        experiment_decision_loop,
        "run_strict_experiment_lifecycles",
        fake_strict,
    )
    result = experiment_decision_loop.run_experiment_decision_loop(
        connection,
        run_id="strict-run",
        artifact_dir=tmp_path / "artifacts",
        limit=4,
        topic_ids=("topic-1",),
    )

    assert result["decision_count"] == 1
    assert len(calls) == 1
    assert calls[0]["limit"] == 4
    assert calls[0]["topic_ids"] == ("topic-1",)
