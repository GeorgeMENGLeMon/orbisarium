from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from getinfo.experiments.evaluator import ExperimentEvaluator
from getinfo.experiments.models import ExperimentDecision, ExperimentRun
from getinfo.experiments.production import run_strict_experiment_lifecycles
from getinfo.intelligence.experiment_executor import (
    classify_historical_experiment_rows,
)


_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def evaluate_measured_experiment(
    run: ExperimentRun,
    *,
    evaluator: ExperimentEvaluator,
) -> ExperimentDecision:
    """Evaluate an already-typed measured run without accepting legacy JSON."""

    return evaluator.evaluate(run)


def run_experiment_decision_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 20,
    topic_ids: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    """Deprecated alias; decisions are derived only inside the strict lifecycle."""

    result = run_strict_experiment_lifecycles(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        repository_root=_REPOSITORY_ROOT,
        limit=limit,
        topic_ids=topic_ids,
    )
    legacy = classify_historical_experiment_rows(conn, run_id=run_id)
    return {
        **result,
        "legacy_classifications": legacy,
        "legacy_classified_count": sum(legacy.values()),
    }


__all__ = ["evaluate_measured_experiment", "run_experiment_decision_loop"]
