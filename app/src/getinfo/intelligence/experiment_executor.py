from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.experiments.external_compute import compile_external_compute_request
from getinfo.experiments.models import (
    ExperimentBlueprint,
    ExperimentRun,
    ExternalComputeRequest,
    classify_legacy_experiment,
)
from getinfo.experiments.production import run_strict_experiment_lifecycles
from getinfo.experiments.runners import LocalExperimentRunner


SAFE_EXECUTION_MODES = frozenset(
    {"deterministic_metric", "python_script_smoke_test", "pytest_smoke_test"}
)
_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def execute_measured_experiment(
    blueprint: ExperimentBlueprint,
    *,
    runner: LocalExperimentRunner,
    run_id: str,
    external_adapter_name: str = "unconfigured",
    external_provider: str = "unconfigured",
    data_egress_policy: str = "no data egress approved",
) -> ExperimentRun | ExternalComputeRequest:
    """Compatibility entry for typed callers; loose JSON never reaches this route."""

    missing_capabilities = runner.missing_capabilities(blueprint)
    if missing_capabilities:
        return compile_external_compute_request(
            blueprint=blueprint,
            run_id=run_id,
            missing_capabilities=missing_capabilities,
            artifact_root=runner.artifact_root,
            adapter_name=external_adapter_name,
            provider=external_provider,
            data_egress_policy=data_egress_policy,
        )
    return runner.run(blueprint, run_id=run_id)


def classify_historical_experiment_rows(
    connection: sqlite3.Connection,
    *,
    run_id: str,
) -> dict[str, int]:
    """Inspect legacy rows without executing, promoting, or rewriting them."""

    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        """
        SELECT plan_json, raw_json
        FROM experiment_runs
        WHERE run_id=? AND experiment_type <> 'strict_snapshot_bound'
        """,
        (run_id,),
    ).fetchall()
    counts = {
        "measured": 0,
        "planned_only": 0,
        "fixture": 0,
        "synthetic": 0,
        "unverifiable": 0,
    }
    for row in rows:
        payload: dict[str, Any] = {}
        for field in ("plan_json", "raw_json"):
            try:
                value = json.loads(str(row[field] or "{}"))
            except json.JSONDecodeError:
                value = {}
            if isinstance(value, dict):
                payload.update(value)
        counts[classify_legacy_experiment(payload)] += 1
    return counts


def run_guarded_experiments(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
    budget_points: int = 5,
    topic_ids: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    """Deprecated alias for the one strict lifecycle plus read-only legacy inventory."""

    result = run_strict_experiment_lifecycles(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        repository_root=_REPOSITORY_ROOT,
        limit=limit,
        budget_points=budget_points,
        topic_ids=topic_ids,
    )
    legacy = classify_historical_experiment_rows(conn, run_id=run_id)
    return {
        **result,
        "legacy_classifications": legacy,
        "legacy_classified_count": sum(legacy.values()),
    }


__all__ = [
    "SAFE_EXECUTION_MODES",
    "classify_historical_experiment_rows",
    "execute_measured_experiment",
    "run_guarded_experiments",
]
