from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from getinfo.experiments.lifecycle import StrictExperimentLifecycleService
from getinfo.experiments.lifecycle_models import (
    ExperimentLifecycleRequest,
    ExperimentLifecycleResult,
)
from getinfo.experiments.models import canonical_sha256
from getinfo.experiments.persistence import ExperimentLifecycleRepository
from getinfo.experiments.serialization import run_from_dict
from getinfo.utils import append_jsonl, utc_now, write_json


_TIER_COSTS = {
    "smoke_test": 1,
    "reproduction": 2,
    "extension": 3,
    "ablation": 2,
    "benchmark": 3,
    "system_build": 4,
}
_SOURCE_STATUSES = (
    "candidate",
    "queued",
    "strict_compile_blocked",
)


def _request_id(request: ExperimentLifecycleRequest) -> str:
    return "experiment-lifecycle-request-" + canonical_sha256(request.to_dict())[:24]


def _request_payload(
    request: ExperimentLifecycleRequest,
    *,
    source_blueprint_id: str | None = None,
) -> dict[str, Any]:
    request_dict = request.to_dict()
    return {
        "schema_version": 2,
        "kind": "strict_experiment_lifecycle_request",
        "request": request_dict,
        "request_sha256": canonical_sha256(request_dict),
        "source_blueprint_id": source_blueprint_id,
    }


def stage_experiment_lifecycle_request(
    connection: Any,
    request: ExperimentLifecycleRequest,
    *,
    source_blueprint_id: str | None = None,
) -> str:
    """Stage typed work without claiming that it is a compiled blueprint."""

    repository = ExperimentLifecycleRepository(connection)
    request_id = _request_id(request)
    now = utc_now()
    payload = _request_payload(
        request,
        source_blueprint_id=source_blueprint_id,
    )
    with repository.transaction() as executor:
        executor.execute(
            repository._sql(
                """
                INSERT INTO experiment_blueprints
                  (id, topic_id, research_idea_id, tier, experiment_type, title,
                   status, dataset, code_plan, compute_estimate, evaluation_metric,
                   falsification_criteria, blueprint_json, created_at, updated_at)
                VALUES (?, ?, NULL, 'request', 'strict_lifecycle_request', ?,
                        'strict_queued', '', '', '', '', '', ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  status=CASE
                    WHEN experiment_blueprints.status='strict_consumed'
                      THEN experiment_blueprints.status
                    ELSE 'strict_queued'
                  END,
                  blueprint_json=CASE
                    WHEN experiment_blueprints.status='strict_consumed'
                      THEN experiment_blueprints.blueprint_json
                    ELSE excluded.blueprint_json
                  END,
                  updated_at=excluded.updated_at
                """
            ),
            (
                request_id,
                request.topic_id,
                f"Strict request [{request_id[-8:]}]",
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
    return request_id


def _source_blueprints(
    repository: ExperimentLifecycleRepository,
    *,
    run_id: str,
    topic_ids: tuple[str, ...],
    limit: int,
) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    topic_clause = ""
    params: list[Any] = [run_id]
    if topic_ids:
        topic_clause = (
            " AND eb.topic_id IN ("
            + ",".join("?" for _ in topic_ids)
            + ")"
        )
        params.extend(topic_ids)
    params.extend(_SOURCE_STATUSES)
    params.append(limit)
    status_placeholders = ",".join("?" for _ in _SOURCE_STATUSES)
    return repository._read_all(
        f"""
        SELECT eb.id, eb.topic_id, eb.blueprint_json
        FROM experiment_blueprints eb
        JOIN research_ideas ri ON ri.id=eb.research_idea_id
        WHERE ri.run_id=?
          AND eb.experiment_type NOT IN (
            'strict_lifecycle_request',
            'strict_snapshot_bound'
          )
          {topic_clause}
          AND eb.status IN ({status_placeholders})
        ORDER BY eb.created_at ASC, eb.id ASC
        LIMIT ?
        """,
        tuple(params),
    )


def _embedded_request(payload: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("execution_request", "strict_lifecycle_request"):
        value = payload.get(key)
        if isinstance(value, dict):
            return value
    if (
        payload.get("kind") == "strict_experiment_lifecycle_request"
        and isinstance(payload.get("request"), dict)
    ):
        return dict(payload["request"])
    return None


def _update_source_status(
    repository: ExperimentLifecycleRepository,
    *,
    blueprint_id: str,
    status: str,
) -> None:
    with repository.transaction() as executor:
        executor.execute(
            repository._sql(
                """
                UPDATE experiment_blueprints
                SET status=?, updated_at=?
                WHERE id=?
                """
            ),
            (status, utc_now(), blueprint_id),
        )


def _compile_source_requests(
    repository: ExperimentLifecycleRepository,
    *,
    connection: Any,
    run_id: str,
    topic_ids: tuple[str, ...],
    limit: int,
) -> tuple[int, list[dict[str, Any]]]:
    compiled = 0
    blockers: list[dict[str, Any]] = []
    for row in _source_blueprints(
        repository,
        run_id=run_id,
        topic_ids=topic_ids,
        limit=limit,
    ):
        blueprint_id = str(row["id"])
        try:
            payload = json.loads(str(row["blueprint_json"]))
            if not isinstance(payload, dict):
                raise ValueError("blueprint payload must be an object")
            raw_request = _embedded_request(payload)
            if raw_request is None:
                blockers.append(
                    {
                        "blueprint_id": blueprint_id,
                        "reason": "strict_execution_request_missing",
                    }
                )
                _update_source_status(
                    repository,
                    blueprint_id=blueprint_id,
                    status="strict_compile_blocked",
                )
                continue
            request = ExperimentLifecycleRequest.from_dict(raw_request)
            if request.contract_run_id != run_id:
                raise ValueError("execution request contract_run_id mismatch")
            if request.topic_id != str(row["topic_id"]):
                raise ValueError("execution request topic_id mismatch")
            stage_experiment_lifecycle_request(
                connection,
                request,
                source_blueprint_id=blueprint_id,
            )
            _update_source_status(
                repository,
                blueprint_id=blueprint_id,
                status="strict_compiled",
            )
            compiled += 1
        except Exception as exc:
            blockers.append(
                {
                    "blueprint_id": blueprint_id,
                    "reason": (
                        "strict_execution_request_invalid:"
                        f"{type(exc).__name__}:{str(exc)[:240]}"
                    ),
                }
            )
            _update_source_status(
                repository,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
            )
    return compiled, blockers


def _queued_requests(
    repository: ExperimentLifecycleRepository,
    *,
    run_id: str,
    topic_ids: tuple[str, ...],
    limit: int,
) -> list[tuple[str, ExperimentLifecycleRequest]]:
    if limit <= 0:
        return []
    topic_clause = ""
    params: list[Any] = []
    if topic_ids:
        topic_clause = (
            " AND topic_id IN ("
            + ",".join("?" for _ in topic_ids)
            + ")"
        )
        params.extend(topic_ids)
    rows = repository._read_all(
        f"""
        SELECT id, blueprint_json
        FROM experiment_blueprints
        WHERE status='strict_queued'
          AND experiment_type='strict_lifecycle_request'
          {topic_clause}
        ORDER BY created_at ASC, id ASC
        """,
        tuple(params),
    )
    queued: list[tuple[str, ExperimentLifecycleRequest]] = []
    for row in rows:
        payload = json.loads(str(row["blueprint_json"]))
        raw_request = payload.get("request")
        if not isinstance(raw_request, dict):
            raise ValueError("strict queued request payload is invalid")
        if canonical_sha256(raw_request) != str(
            payload.get("request_sha256") or ""
        ):
            raise ValueError("strict queued request hash is invalid")
        request = ExperimentLifecycleRequest.from_dict(raw_request)
        if request.contract_run_id == run_id:
            queued.append((str(row["id"]), request))
            if len(queued) >= limit:
                break
    return queued


def _associate_result(
    repository: ExperimentLifecycleRepository,
    *,
    request_id: str,
    request: ExperimentLifecycleRequest,
    result: ExperimentLifecycleResult,
) -> None:
    now = utc_now()
    with repository.transaction() as executor:
        request_cursor = executor.execute(
            repository._sql(
                """
                SELECT blueprint_json
                FROM experiment_blueprints
                WHERE id=?
                """
            ),
            (request_id,),
        )
        request_row = request_cursor.fetchone()
        if request_row is None:
            raise ValueError("strict lifecycle request disappeared")
        request_raw = (
            request_row[0]
            if not hasattr(request_row, "keys")
            else request_row["blueprint_json"]
        )
        payload = json.loads(str(request_raw))
        raw_request = payload.get("request")
        if (
            not isinstance(raw_request, dict)
            or canonical_sha256(raw_request)
            != str(payload.get("request_sha256") or "")
        ):
            raise ValueError("strict lifecycle request changed before attribution")
        payload["lifecycle_result"] = {
            "blueprint_id": result.blueprint.blueprint_id,
            "blueprint_sha256": result.blueprint.blueprint_sha256,
            "outcome_run_id": result.outcome.run_id,
            "decision_id": (
                result.decision.decision_id if result.decision is not None else None
            ),
            "replayed": result.replayed,
            "associated_at": now,
        }
        executor.execute(
            repository._sql(
                """
                UPDATE experiment_blueprints
                SET status='strict_consumed', blueprint_json=?, updated_at=?
                WHERE id=?
                """
            ),
            (
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                request_id,
            ),
        )
        run_cursor = executor.execute(
            repository._sql(
                "SELECT raw_json FROM experiment_runs WHERE id=?"
            ),
            (result.outcome.run_id,),
        )
        run_row = run_cursor.fetchone()
        if run_row is None:
            raise ValueError("strict lifecycle outcome disappeared before attribution")
        run_raw = (
            run_row[0]
            if not hasattr(run_row, "keys")
            else run_row["raw_json"]
        )
        run_payload = json.loads(str(run_raw))
        lifecycle = run_payload.get("strict_lifecycle")
        if not isinstance(lifecycle, dict):
            raise ValueError("strict lifecycle outcome metadata is invalid")
        contract_run_ids = list(
            dict.fromkeys(
                [
                    *(
                        str(item)
                        for item in lifecycle.get("contract_run_ids", ())
                        if str(item).strip()
                    ),
                    request.contract_run_id,
                ]
            )
        )
        lifecycle["contract_run_ids"] = contract_run_ids
        executor.execute(
            repository._sql(
                "UPDATE experiment_runs SET raw_json=? WHERE id=?"
            ),
            (
                json.dumps(run_payload, ensure_ascii=False, sort_keys=True),
                result.outcome.run_id,
            ),
        )


def _mark_request_blocked(
    repository: ExperimentLifecycleRepository,
    *,
    request_id: str,
    error: str,
) -> None:
    with repository.transaction() as executor:
        cursor = executor.execute(
            repository._sql(
                "SELECT blueprint_json FROM experiment_blueprints WHERE id=?"
            ),
            (request_id,),
        )
        row = cursor.fetchone()
        payload: dict[str, Any] = {}
        if row is not None:
            raw = row[0] if not hasattr(row, "keys") else row["blueprint_json"]
            decoded = json.loads(str(raw))
            if isinstance(decoded, dict):
                payload = decoded
        payload["last_error"] = error[:500]
        executor.execute(
            repository._sql(
                """
                UPDATE experiment_blueprints
                SET status='strict_blocked', blueprint_json=?, updated_at=?
                WHERE id=?
                """
            ),
            (
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                utc_now(),
                request_id,
            ),
        )


def _associated_run_ids(
    repository: ExperimentLifecycleRepository,
    *,
    run_id: str,
) -> list[str]:
    rows = repository._read_all(
        """
        SELECT blueprint_json
        FROM experiment_blueprints
        WHERE status='strict_consumed'
          AND experiment_type='strict_lifecycle_request'
        ORDER BY created_at ASC, id ASC
        """
    )
    associated: list[str] = []
    for row in rows:
        payload = json.loads(str(row["blueprint_json"]))
        raw_request = payload.get("request")
        lifecycle_result = payload.get("lifecycle_result")
        if not isinstance(raw_request, dict) or not isinstance(
            lifecycle_result,
            dict,
        ):
            continue
        if str(raw_request.get("contract_run_id") or "") != run_id:
            continue
        physical_run_id = str(
            lifecycle_result.get("outcome_run_id") or ""
        ).strip()
        if physical_run_id:
            associated.append(physical_run_id)
    direct = repository._read_all(
        """
        SELECT id
        FROM experiment_runs
        WHERE run_id=? AND experiment_type='strict_snapshot_bound'
        ORDER BY id ASC
        """,
        (run_id,),
    )
    associated.extend(str(row["id"]) for row in direct)
    return list(dict.fromkeys(associated))


def _summary(
    repository: ExperimentLifecycleRepository,
    *,
    run_id: str,
) -> dict[str, int]:
    physical_run_ids = _associated_run_ids(repository, run_id=run_id)
    external = 0
    measured = 0
    decisions = 0
    qualified = 0
    for physical_run_id in physical_run_ids:
        row = repository._read_one(
            """
            SELECT raw_json
            FROM experiment_runs
            WHERE id=? AND experiment_type='strict_snapshot_bound'
            """,
            (physical_run_id,),
        )
        if row is None:
            continue
        raw = json.loads(str(row["raw_json"]))
        external += int(isinstance(raw.get("external_request"), dict))
        run_payload = raw.get("run")
        if isinstance(run_payload, dict):
            run = run_from_dict(run_payload)
            measured += int(run.status == "measured")
            qualified += int(run.research_outcome_qualified)
        decision_row = repository._read_one(
            "SELECT id FROM experiment_decisions WHERE experiment_run_id=?",
            (physical_run_id,),
        )
        decisions += int(decision_row is not None)
    lifecycle_count = len(physical_run_ids)
    return {
        "lifecycle_count": lifecycle_count,
        "experiment_count": lifecycle_count,
        "ready_count": lifecycle_count,
        "executed_count": measured,
        "decision_count": decisions,
        "external_request_count": external,
        "research_outcome_candidate_count": qualified,
        "benchmark_experiment_count": 0,
    }


def run_strict_experiment_lifecycles(
    connection: Any,
    *,
    run_id: str,
    artifact_dir: Path,
    repository_root: Path,
    limit: int = 10,
    budget_points: int | None = None,
    topic_ids: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    """Compile and consume strict requests through the production lifecycle."""

    explicit_topic_scope = topic_ids is not None
    repository = ExperimentLifecycleRepository(connection)
    selected_topics = tuple(
        dict.fromkeys(
            str(item).strip()
            for item in (topic_ids or ())
            if str(item).strip()
        )
    )
    execution_limit = max(0, int(limit))
    artifact_dir = Path(artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "strict-experiment-lifecycle.jsonl"
    if explicit_topic_scope and not selected_topics:
        summary = {
            "status": "blocked",
            "run_id": run_id,
            "lifecycle_count": 0,
            "experiment_count": 0,
            "ready_count": 0,
            "executed_count": 0,
            "decision_count": 0,
            "external_request_count": 0,
            "research_outcome_candidate_count": 0,
            "benchmark_experiment_count": 0,
            "compiled_request_count": 0,
            "compile_blocked_count": 1,
            "new_lifecycle_count": 0,
            "replayed_lifecycle_count": 0,
            "blocked_count": 1,
            "execution_blocked_count": 0,
            "budget_points": (
                None if budget_points is None else max(0, int(budget_points))
            ),
            "budget_used": 0,
            "budget_deferred_count": 0,
            "selected_topic_ids": [],
            "blockers": [
                {"blueprint_id": None, "reason": "empty_topic_scope"}
            ],
        }
        write_json(
            artifact_dir / "strict-experiment-lifecycle-result.json",
            summary,
        )
        append_jsonl(
            trace_path,
            {
                "event": "strict_experiment_lifecycle.batch_completed",
                **summary,
                "at": utc_now(),
            },
        )
        return summary
    compiled_count, blockers = _compile_source_requests(
        repository,
        connection=connection,
        run_id=run_id,
        topic_ids=selected_topics,
        limit=execution_limit,
    )
    queued = _queued_requests(
        repository,
        run_id=run_id,
        topic_ids=selected_topics,
        limit=execution_limit,
    )
    new_count = 0
    replay_count = 0
    execution_blocked_count = 0
    budget_used = 0
    budget_deferred_count = 0
    budget_limit = (
        None if budget_points is None else max(0, int(budget_points))
    )
    for request_id, request in queued:
        cost = _TIER_COSTS.get(request.tier, 2)
        if budget_limit is not None and budget_used + cost > budget_limit:
            budget_deferred_count += 1
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_lifecycle.deferred",
                    "request_id": request_id,
                    "reason": "budget_exhausted",
                    "cost": cost,
                    "budget_used": budget_used,
                    "budget_points": budget_limit,
                    "at": utc_now(),
                },
            )
            continue
        budget_used += cost
        try:
            result = StrictExperimentLifecycleService(
                connection,
                artifact_root=artifact_dir / "strict-experiments",
                repository_root=repository_root,
            ).execute(request)
            new_count += int(not result.replayed)
            replay_count += int(result.replayed)
            _associate_result(
                repository,
                request_id=request_id,
                request=request,
                result=result,
            )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_lifecycle.completed",
                    "request_id": request_id,
                    "blueprint_id": result.blueprint.blueprint_id,
                    "run_id": result.outcome.run_id,
                    "replayed": result.replayed,
                    "decision_id": (
                        result.decision.decision_id
                        if result.decision is not None
                        else None
                    ),
                    "at": utc_now(),
                },
            )
        except Exception as exc:
            execution_blocked_count += 1
            _mark_request_blocked(
                repository,
                request_id=request_id,
                error=f"{type(exc).__name__}: {exc}",
            )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_lifecycle.blocked",
                    "request_id": request_id,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:500],
                    "at": utc_now(),
                },
            )
    lifecycle_summary = _summary(repository, run_id=run_id)
    if (
        lifecycle_summary["lifecycle_count"] == 0
        and not blockers
        and execution_blocked_count == 0
        and budget_deferred_count == 0
    ):
        blockers.append(
            {
                "blueprint_id": None,
                "reason": "no_executable_experiment_request",
            }
    )
    compile_blocked_count = len(blockers)
    blocked_count = compile_blocked_count + execution_blocked_count
    incomplete_count = blocked_count + budget_deferred_count
    status = (
        "blocked"
        if incomplete_count and lifecycle_summary["lifecycle_count"] == 0
        else "partial"
        if incomplete_count
        else "pass"
    )
    summary = {
        "status": status,
        "run_id": run_id,
        **lifecycle_summary,
        "compiled_request_count": compiled_count,
        "compile_blocked_count": compile_blocked_count,
        "new_lifecycle_count": new_count,
        "replayed_lifecycle_count": replay_count,
        "blocked_count": blocked_count,
        "execution_blocked_count": execution_blocked_count,
        "budget_points": budget_limit,
        "budget_used": budget_used,
        "budget_deferred_count": budget_deferred_count,
        "selected_topic_ids": list(selected_topics),
        "blockers": blockers,
    }
    write_json(
        artifact_dir / "strict-experiment-lifecycle-result.json",
        summary,
    )
    append_jsonl(
        trace_path,
        {
            "event": "strict_experiment_lifecycle.batch_completed",
            **summary,
            "at": utc_now(),
        },
    )
    return summary
