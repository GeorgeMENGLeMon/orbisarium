from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator, Sequence

from getinfo.experiments.evaluator import ExperimentEvaluator
from getinfo.experiments.lifecycle_models import (
    ExperimentLifecycleRequest,
    ExperimentLifecycleResult,
    dossier_hypothesis_from_dict,
)
from getinfo.experiments.models import (
    ExperimentBlueprint,
    ExperimentDecision,
    ExperimentRun,
    ExternalComputeRequest,
    canonical_sha256,
)
from getinfo.experiments.serialization import (
    blueprint_from_dict,
    blueprint_to_dict,
    decision_from_dict,
    decision_to_dict,
    external_request_from_dict,
    external_request_to_dict,
    run_from_dict,
    run_to_dict,
)
from getinfo.utils import utc_now


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(*parts: object, size: int = 32) -> str:
    return hashlib.sha256(
        "\0".join(str(part) for part in parts).encode("utf-8")
    ).hexdigest()[:size]


def _evaluation_projection(
    run: ExperimentRun,
    decision: ExperimentDecision,
    *,
    contract_run_id: str,
    topic_id: str,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    primary_metric = next(
        (
            metric
            for metric in run.blueprint.metrics
            if metric.role == "promotion"
        ),
        run.blueprint.metrics[0],
    )
    baseline_observation = next(
        (
            item
            for item in run.observations
            if item.metric_name == primary_metric.name
            and item.variant == "baseline"
        ),
        None,
    )
    candidate_observation = next(
        (
            item
            for item in run.observations
            if item.metric_name == primary_metric.name
            and item.variant == "candidate"
        ),
        None,
    )
    status = (
        "passed"
        if decision.kind == "keep_proposal"
        else "failed"
        if decision.kind == "revert_recommended"
        else "needs_review"
    )
    metric_payload = {
        "measurement_class": run.measurement_class,
        "metric_name": primary_metric.name,
        "baseline_score": (
            baseline_observation.statistic
            if baseline_observation is not None
            else None
        ),
        "candidate_score": (
            candidate_observation.statistic
            if candidate_observation is not None
            else None
        ),
        "run_id": contract_run_id,
        "topic_id": topic_id,
        "evidence_ids": list(run.blueprint.evidence_ids),
        "observations": [asdict(item) for item in run.observations],
    }
    raw_payload = {
        "schema_version": 2,
        "measurement_class": run.measurement_class,
        "research_outcome_qualified": run.research_outcome_qualified,
        "blueprint_sha256": run.blueprint.blueprint_sha256,
        "run_id": contract_run_id,
        "topic_id": topic_id,
        "evidence_ids": list(run.blueprint.evidence_ids),
        "source": "strict_experiment_lifecycle",
    }
    return status, metric_payload, raw_payload


def _row(cursor: Any, value: Sequence[Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, sqlite3.Row):
        return dict(value)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, value, strict=False))


class ExperimentLifecycleRepository:
    def __init__(self, connection: Any) -> None:
        self.connection = connection
        self.dialect = "sqlite" if isinstance(connection, sqlite3.Connection) else "postgres"
        if self.dialect == "sqlite":
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            nested = bool(self.connection.in_transaction)
            savepoint = "task13_experiment_lifecycle"
            if nested:
                self.connection.execute(f"SAVEPOINT {savepoint}")
            else:
                self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                if nested:
                    self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                else:
                    self.connection.commit()
            except Exception:
                if nested:
                    self.connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                elif self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return
        transaction_factory = getattr(self.connection, "transaction", None)
        if not callable(transaction_factory):
            raise TypeError(
                "PostgreSQL experiment persistence requires connection.transaction()"
            )
        with transaction_factory():
            with self.connection.cursor() as cursor:
                yield cursor

    def _read_one(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return _row(cursor, cursor.fetchone())
        with self.connection.cursor() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return _row(cursor, cursor.fetchone())

    def _read_all(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return [
                item
                for value in cursor.fetchall()
                if (item := _row(cursor, value)) is not None
            ]
        with self.connection.cursor() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return [
                item
                for value in cursor.fetchall()
                if (item := _row(cursor, value)) is not None
            ]

    def load_blueprint(self, blueprint_id: str) -> ExperimentBlueprint:
        row = self._read_one(
            "SELECT blueprint_json FROM experiment_blueprints WHERE id=?",
            (blueprint_id,),
        )
        if row is None:
            raise ValueError("experiment blueprint does not exist")
        try:
            stored = json.loads(str(row["blueprint_json"]))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("stored experiment blueprint is invalid") from exc
        if (
            not isinstance(stored, dict)
            or stored.get("schema_version") != 2
            or stored.get("kind") != "strict_experiment_blueprint"
            or not isinstance(stored.get("blueprint"), dict)
        ):
            raise ValueError("stored experiment blueprint is not strict v2")
        blueprint = blueprint_from_dict(dict(stored["blueprint"]))
        if (
            blueprint.blueprint_id != blueprint_id
            or str(stored["blueprint"].get("blueprint_sha256") or "")
            != blueprint.blueprint_sha256
        ):
            raise ValueError("stored experiment blueprint hash mismatch")
        return blueprint

    def source_snapshot(
        self,
        request: ExperimentLifecycleRequest,
    ) -> tuple[dict[str, Any], tuple[str, ...]]:
        row = self._read_one(
            """
            SELECT id, dossier_id, snapshot_json, content_sha256
            FROM dossier_snapshots
            WHERE id=?
            """,
            (request.source_snapshot_id,),
        )
        if row is None:
            raise ValueError("canonical source snapshot does not exist")
        if str(row["dossier_id"]) != request.hypothesis.dossier_id:
            raise ValueError("source snapshot belongs to another dossier")
        payload = json.loads(str(row["snapshot_json"]))
        canonical_hash = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
        if canonical_hash != str(row["content_sha256"]):
            raise ValueError("stored source snapshot hash is invalid")
        if canonical_hash != request.source_snapshot_sha256:
            raise ValueError("source snapshot hash changed")
        hypotheses = {
            str(item.get("id")): item
            for item in payload.get("hypotheses", [])
            if isinstance(item, dict)
        }
        frozen_payload = hypotheses.get(request.hypothesis.id)
        if frozen_payload is None:
            raise ValueError("hypothesis is not present in source snapshot")
        frozen_hypothesis = dossier_hypothesis_from_dict(frozen_payload)
        if frozen_hypothesis != request.hypothesis:
            raise ValueError("hypothesis does not match source snapshot")
        evidence_ids = tuple(
            dict.fromkeys(
                str(item.get("evidence_id") or "").strip()
                for item in payload.get("evidence", [])
                if isinstance(item, dict)
                and str(item.get("evidence_id") or "").strip()
            )
        )
        if not set(frozen_hypothesis.evidence_ids) <= set(evidence_ids):
            raise ValueError("source snapshot hypothesis evidence is unresolved")
        current_row = self._read_one(
            """
            SELECT id, dossier_id, question_id, title, statement, status, confidence,
                   falsification_criteria, evidence_ids_json, version, created_at,
                   updated_at, raw_json
            FROM dossier_hypotheses
            WHERE id=?
            """,
            (request.hypothesis.id,),
        )
        if current_row is None:
            raise ValueError("source snapshot hypothesis is stale")
        current_hypothesis = dossier_hypothesis_from_dict(
            {
                **current_row,
                "evidence_ids": json.loads(
                    str(current_row.get("evidence_ids_json") or "[]")
                ),
                "raw": json.loads(str(current_row.get("raw_json") or "{}")),
            }
        )
        if current_hypothesis != frozen_hypothesis:
            raise ValueError("source snapshot hypothesis is stale")
        return payload, frozen_hypothesis.evidence_ids

    def load_result(
        self,
        *,
        run_id: str,
        expected_blueprint_sha256: str,
    ) -> ExperimentLifecycleResult | None:
        row = self._read_one(
            """
            SELECT run_id, topic_id, status, experiment_type, raw_json
            FROM experiment_runs
            WHERE id=?
            """,
            (run_id,),
        )
        if row is None:
            return None
        raw = json.loads(str(row["raw_json"]))
        lifecycle = raw.get("strict_lifecycle")
        if not isinstance(lifecycle, dict):
            raise ValueError("existing experiment row is not a strict lifecycle result")
        if str(lifecycle.get("blueprint_sha256") or "") != expected_blueprint_sha256:
            raise ValueError("experiment run identity collides with another blueprint")
        raw_blueprint = lifecycle.get("blueprint")
        if not isinstance(raw_blueprint, dict):
            raise ValueError("strict lifecycle result is missing its blueprint")
        blueprint = blueprint_from_dict(dict(raw_blueprint))
        if (
            str(raw_blueprint.get("blueprint_sha256") or "")
            != blueprint.blueprint_sha256
            or blueprint.blueprint_sha256 != expected_blueprint_sha256
        ):
            raise ValueError("persisted lifecycle blueprint hash is invalid")
        if isinstance(raw.get("run"), dict):
            outcome: ExperimentRun | ExternalComputeRequest = run_from_dict(raw["run"])
        elif isinstance(raw.get("external_request"), dict):
            outcome = external_request_from_dict(raw["external_request"])
        else:
            raise ValueError("strict lifecycle result is missing its outcome")
        if outcome.run_id != run_id:
            raise ValueError("persisted experiment outcome run identity is invalid")
        if outcome.blueprint.blueprint_sha256 != blueprint.blueprint_sha256:
            raise ValueError("persisted outcome blueprint does not match lifecycle blueprint")
        expected_status = (
            "external_compute_requested"
            if isinstance(outcome, ExternalComputeRequest)
            else "executed_passed"
            if outcome.status == "measured"
            else "executed_failed"
            if outcome.status == "failed"
            else outcome.status
        )
        if (
            str(row["experiment_type"]) != "strict_snapshot_bound"
            or str(row["status"]) != expected_status
        ):
            raise ValueError("persisted lifecycle columns do not match typed outcome")
        if isinstance(outcome, ExperimentRun):
            refs = (
                outcome.baseline_ref,
                outcome.candidate_ref,
                *outcome.artifacts,
            )
            if any(not ref.verify_local() for ref in refs):
                raise ValueError("persisted experiment run artifact integrity failed")
            receipt = outcome.runner_receipt
            if (
                receipt.git_commit != blueprint.environment.git_commit
                or receipt.dependency_lock_sha256
                != blueprint.environment.dependency_lock.content_sha256
                or receipt.inherited_secret_names
            ):
                raise ValueError("persisted experiment runner receipt is invalid")
            if receipt.route == "local":
                expected_manifest = canonical_sha256(
                    {
                        "blueprint_sha256": blueprint.blueprint_sha256,
                        "physical_execution_id": receipt.physical_execution_id,
                        "dataset_manifest_sha256": blueprint.dataset.manifest_sha256,
                        "environment_manifest_sha256": (
                            blueprint.environment.manifest_sha256
                        ),
                        "baseline_artifact_sha256": (
                            blueprint.baseline.artifact.content_sha256
                        ),
                        "candidate_artifact_sha256": (
                            blueprint.candidate.artifact.content_sha256
                        ),
                        "baseline_command": list(receipt.baseline_command),
                        "candidate_command": list(receipt.candidate_command),
                        "validation_command": list(receipt.validation_command),
                        "limits": list(receipt.enforced_limits),
                        "network_disabled": receipt.network_disabled,
                    }
                )
                if expected_manifest != outcome.execution_manifest_sha256:
                    raise ValueError(
                        "persisted experiment execution manifest is invalid"
                    )
        elif (
            not outcome.job_bundle.verify_local()
            or outcome.blueprint.blueprint_sha256 != blueprint.blueprint_sha256
        ):
            raise ValueError("persisted external compute request is invalid")
        decision_row = self._read_one(
            """
            SELECT decision_type, status, raw_json
            FROM experiment_decisions
            WHERE experiment_run_id=?
            """,
            (run_id,),
        )
        decision = (
            decision_from_dict(json.loads(str(decision_row["raw_json"]))["decision"])
            if decision_row is not None
            else None
        )
        if isinstance(outcome, ExperimentRun):
            if decision is None:
                raise ValueError("persisted experiment run is missing its decision")
            if (
                str(decision_row.get("decision_type") or "") != decision.kind
                or str(decision_row.get("status") or "") != "recorded"
            ):
                raise ValueError("persisted experiment decision columns are invalid")
            ExperimentEvaluator(
                proposal_root=Path(decision.proposal_ref.location).parent
                if decision.proposal_ref is not None
                else Path(".")
            ).validate_persisted(outcome, decision)
            evaluation_row = self._read_one(
                """
                SELECT status, metric_json, raw_json
                FROM result_evaluations
                WHERE experiment_run_id=?
                """,
                (run_id,),
            )
            if evaluation_row is None:
                raise ValueError(
                    "persisted result evaluation is missing"
                )
            (
                expected_evaluation_status,
                expected_metric_payload,
                expected_evaluation_raw,
            ) = _evaluation_projection(
                outcome,
                decision,
                contract_run_id=str(row["run_id"]),
                topic_id=str(row["topic_id"]),
            )
            if (
                str(evaluation_row["status"]) != expected_evaluation_status
                or _canonical_json(
                    json.loads(str(evaluation_row["metric_json"]))
                )
                != _canonical_json(expected_metric_payload)
                or _canonical_json(
                    json.loads(str(evaluation_row["raw_json"]))
                )
                != _canonical_json(expected_evaluation_raw)
            ):
                raise ValueError(
                    "persisted result evaluation does not match typed lifecycle"
                )
        elif decision is not None:
            raise ValueError(
                "unexecuted external compute request cannot have a decision"
            )
        return ExperimentLifecycleResult(
            blueprint=blueprint,
            outcome=outcome,
            decision=decision,
            replayed=True,
            completion_event_id=(
                str(lifecycle["completion_event_id"])
                if lifecycle.get("completion_event_id")
                else None
            ),
            output_snapshot_id=(
                str(lifecycle["output_snapshot_id"])
                if lifecycle.get("output_snapshot_id")
                else None
            ),
        )

    def persist(
        self,
        *,
        request: ExperimentLifecycleRequest,
        blueprint: ExperimentBlueprint,
        outcome: ExperimentRun | ExternalComputeRequest,
        decision: ExperimentDecision | None,
    ) -> ExperimentLifecycleResult:
        now = utc_now()
        completion_event_id: str | None = None
        output_snapshot_id: str | None = None
        blueprint_payload = blueprint_to_dict(blueprint)
        run_id = outcome.run_id
        with self.transaction() as executor:
            if self.dialect == "postgres":
                lock_key = int(hashlib.sha256(run_id.encode()).hexdigest()[:16], 16)
                if lock_key >= 2**63:
                    lock_key -= 2**64
                executor.execute(
                    self._sql("SELECT pg_advisory_xact_lock(?)"),
                    (lock_key,),
                )
            existing = executor.execute(
                self._sql("SELECT raw_json FROM experiment_runs WHERE id=?"),
                (run_id,),
            ).fetchone()
            if existing is not None:
                replay = self.load_result(
                    run_id=run_id,
                    expected_blueprint_sha256=blueprint.blueprint_sha256,
                )
                if replay is None:
                    raise ValueError(
                        "concurrent experiment lifecycle result disappeared"
                    )
                return replay
            executor.execute(
                self._sql(
                    """
                    INSERT INTO experiment_blueprints
                      (id, topic_id, research_idea_id, tier, experiment_type, title,
                       status, dataset, code_plan, compute_estimate, evaluation_metric,
                       falsification_criteria, blueprint_json, created_at, updated_at)
                    VALUES (?, ?, NULL, ?, 'strict_snapshot_bound', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    blueprint.blueprint_id,
                    request.topic_id,
                    blueprint.tier,
                    f"{request.hypothesis.title} [{blueprint.blueprint_id[-8:]}]",
                    (
                        "external_compute_requested"
                        if isinstance(outcome, ExternalComputeRequest)
                        else outcome.status
                    ),
                    blueprint.dataset.name,
                    blueprint.candidate.variant_id,
                    _canonical_json(asdict(blueprint.budget)),
                    ", ".join(metric.name for metric in blueprint.metrics),
                    blueprint.falsification_rule,
                    _canonical_json(
                        {
                            "schema_version": 2,
                            "kind": "strict_experiment_blueprint",
                            "blueprint": blueprint_payload,
                        }
                    ),
                    now,
                    now,
                ),
            )
            run_payload = (
                {"run": run_to_dict(outcome)}
                if isinstance(outcome, ExperimentRun)
                else {"external_request": external_request_to_dict(outcome)}
            )
            lifecycle_payload: dict[str, Any] = {
                "schema_version": 2,
                "blueprint_sha256": blueprint.blueprint_sha256,
                "blueprint": blueprint_payload,
                "source_snapshot_id": blueprint.source_snapshot_id,
                "source_snapshot_sha256": blueprint.source_snapshot_sha256,
                "contract_run_ids": [request.contract_run_id],
                "completion_event_id": None,
                "output_snapshot_id": None,
            }
            database_run_status = (
                "external_compute_requested"
                if isinstance(outcome, ExternalComputeRequest)
                else "executed_passed"
                if outcome.status == "measured"
                else "executed_failed"
                if outcome.status == "failed"
                else outcome.status
            )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO experiment_runs
                      (id, run_id, analysis_artifact_id, topic_id, status,
                       experiment_type, title, plan_json, started_at, finished_at, raw_json)
                    VALUES (?, ?, NULL, ?, ?, 'strict_snapshot_bound', ?, ?, ?, ?, ?)
                    """
                ),
                (
                    run_id,
                    request.contract_run_id,
                    request.topic_id,
                    database_run_status,
                    request.hypothesis.title,
                    _canonical_json(blueprint_payload),
                    getattr(outcome, "started_at", now),
                    getattr(outcome, "finished_at", None),
                    _canonical_json(
                        {
                            "strict_lifecycle": lifecycle_payload,
                            "evidence_ids": list(blueprint.evidence_ids),
                            **run_payload,
                        }
                    ),
                ),
            )
            if isinstance(outcome, ExperimentRun):
                if decision is None:
                    raise ValueError(
                        "measured experiment run requires a decision"
                    )
                (
                    evaluation_status,
                    metric_payload,
                    evaluation_raw,
                ) = _evaluation_projection(
                    outcome,
                    decision,
                    contract_run_id=request.contract_run_id,
                    topic_id=request.topic_id,
                )
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO result_evaluations
                          (id, experiment_run_id, status, metric_json, finding,
                           raw_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """
                    ),
                    (
                        f"strict-evaluation-{_digest(run_id)}",
                        run_id,
                        evaluation_status,
                        _canonical_json(metric_payload),
                        (
                            "Measured reproducible strict lifecycle result."
                            if outcome.research_outcome_qualified
                            else "Strict lifecycle result is not canonical research evidence."
                        ),
                        _canonical_json(evaluation_raw),
                        now,
                    ),
                )
            if decision is not None:
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO experiment_decisions
                          (id, experiment_run_id, topic_id, decision_type, status,
                           metric_json, rationale, proposal_uri, raw_json,
                           created_at, updated_at)
                        VALUES (?, ?, ?, ?, 'recorded', ?, ?, ?, ?, ?, ?)
                        """
                    ),
                    (
                        decision.decision_id,
                        run_id,
                        request.topic_id,
                        decision.kind,
                        _canonical_json(
                            {"comparisons": [asdict(item) for item in decision.comparisons]}
                        ),
                        decision.falsification_result,
                        decision.proposal_ref.location if decision.proposal_ref else None,
                        _canonical_json(
                            {
                                "schema_version": 2,
                                "decision": decision_to_dict(decision),
                            }
                        ),
                        now,
                        now,
                    ),
                )
                completion_event_id, output_snapshot_id = self._persist_completion(
                    executor,
                    request=request,
                    blueprint=blueprint,
                    run=outcome,
                    decision=decision,
                    now=now,
                )
                lifecycle_payload["completion_event_id"] = completion_event_id
                lifecycle_payload["output_snapshot_id"] = output_snapshot_id
                executor.execute(
                    self._sql("UPDATE experiment_runs SET raw_json=? WHERE id=?"),
                    (
                        _canonical_json(
                            {
                                "strict_lifecycle": lifecycle_payload,
                                "evidence_ids": list(blueprint.evidence_ids),
                                **run_payload,
                            }
                        ),
                        run_id,
                    ),
                )
        return ExperimentLifecycleResult(
            blueprint=blueprint,
            outcome=outcome,
            decision=decision,
            replayed=False,
            completion_event_id=completion_event_id,
            output_snapshot_id=output_snapshot_id,
        )

    def _persist_completion(
        self,
        executor: Any,
        *,
        request: ExperimentLifecycleRequest,
        blueprint: ExperimentBlueprint,
        run: ExperimentRun,
        decision: ExperimentDecision,
        now: str,
    ) -> tuple[str, str]:
        dossier_row = executor.execute(
            self._sql(
                "SELECT version FROM research_dossiers WHERE id=?"
                + (" FOR UPDATE" if self.dialect == "postgres" else "")
            ),
            (blueprint.dossier_id,),
        ).fetchone()
        if dossier_row is None:
            raise ValueError("experiment dossier no longer exists")
        current_version = int(dossier_row[0])
        snapshot_cursor = executor.execute(
            self._sql(
                """
                SELECT snapshot_json
                FROM dossier_snapshots
                WHERE dossier_id=?
                ORDER BY dossier_version DESC, created_at DESC
                LIMIT 1
                """
            ),
            (blueprint.dossier_id,),
        )
        snapshot_row = snapshot_cursor.fetchone()
        if snapshot_row is None:
            raise ValueError("experiment dossier has no canonical snapshot")
        snapshot_payload = json.loads(str(snapshot_row[0]))
        event_sequence = int(
            executor.execute(
                self._sql(
                    "SELECT COALESCE(MAX(sequence_no), 0) FROM dossier_events WHERE dossier_id=?"
                ),
                (blueprint.dossier_id,),
            ).fetchone()[0]
        ) + 1
        completion_event_id = f"dossier_event_experiment_{_digest(run.run_id)}"
        event_payload = {
            "blueprint_id": blueprint.blueprint_id,
            "blueprint_sha256": blueprint.blueprint_sha256,
            "run_id": run.run_id,
            "execution_manifest_sha256": run.execution_manifest_sha256,
            "decision_id": decision.decision_id,
            "decision_kind": decision.kind,
            "research_outcome_qualified": decision.research_outcome_qualified,
            "source_snapshot_id": blueprint.source_snapshot_id,
            "source_snapshot_sha256": blueprint.source_snapshot_sha256,
            "evidence_ids": list(blueprint.evidence_ids),
        }
        executor.execute(
            self._sql(
                """
                INSERT INTO dossier_events
                  (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
                   payload_json, created_at)
                VALUES (?, ?, ?, 'dossier.experiment_completed', 'system',
                        'strict_experiment_lifecycle', ?, ?)
                """
            ),
            (
                completion_event_id,
                blueprint.dossier_id,
                event_sequence,
                _canonical_json(event_payload),
                now,
            ),
        )
        event_projection = {
            "id": completion_event_id,
            "dossier_id": blueprint.dossier_id,
            "sequence_no": event_sequence,
            "event_type": "dossier.experiment_completed",
            "actor_type": "system",
            "actor_id": "strict_experiment_lifecycle",
            "payload": event_payload,
            "created_at": now,
        }
        snapshot_payload.setdefault("events", []).append(event_projection)
        experiments = snapshot_payload.setdefault(
            "experiments",
            {
                "blueprints": [],
                "runs": [],
                "metric_observations": [],
                "decisions": [],
            },
        )
        experiments.setdefault("blueprints", []).append(blueprint_to_dict(blueprint))
        experiments.setdefault("runs", []).append(run_to_dict(run))
        experiments.setdefault("metric_observations", []).extend(
            asdict(item) for item in run.observations
        )
        experiments.setdefault("decisions", []).append(decision_to_dict(decision))
        new_version = current_version + 1
        dossier_projection = snapshot_payload.get("dossier")
        if isinstance(dossier_projection, dict):
            dossier_projection["version"] = new_version
            dossier_projection["updated_at"] = now
        canonical = _canonical_json(snapshot_payload)
        content_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        output_snapshot_id = (
            "dossier_snapshot_" + _digest(blueprint.dossier_id, new_version, content_sha256)
        )
        executor.execute(
            self._sql(
                "UPDATE research_dossiers SET version=?, updated_at=? WHERE id=?"
            ),
            (new_version, now, blueprint.dossier_id),
        )
        executor.execute(
            self._sql(
                """
                INSERT INTO dossier_snapshots
                  (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
                   content_sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                output_snapshot_id,
                blueprint.dossier_id,
                new_version,
                event_sequence,
                canonical,
                content_sha256,
                now,
            ),
        )
        return completion_event_id, output_snapshot_id
