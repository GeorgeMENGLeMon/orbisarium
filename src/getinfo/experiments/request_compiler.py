from __future__ import annotations

import hashlib
import json
import platform
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

from getinfo.dossiers.models import DossierHypothesis
from getinfo.dossiers.repository import SQLDossierRepository
from getinfo.dossiers.service import DossierService
from getinfo.experiments.domain_request_builder import (
    DomainExecutionSpecError,
    UnsafeDomainExecutionSpecError,
    build_domain_lifecycle_request,
)
from getinfo.experiments.lifecycle_models import ExperimentLifecycleRequest
from getinfo.experiments.models import (
    ArtifactRef,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    MetricSpec,
    VariantManifest,
)
from getinfo.experiments.production import stage_experiment_lifecycle_request
from getinfo.utils import append_jsonl, utc_now, write_json


_ELIGIBLE_STATUSES = ("candidate", "queued", "strict_compile_blocked")
_EXECUTABLE_TIERS = ("smoke_test",)
_METRIC_NAME = "evidence_integrity_accuracy"
_PROMOTION_THRESHOLD = 0.20


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        decoded = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default
    return decoded


def _row(cursor: Any, value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, sqlite3.Row):
        return dict(value)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, value, strict=False))


def _read_one(
    connection: Any,
    statement: str,
    params: tuple[Any, ...] = (),
) -> dict[str, Any] | None:
    cursor = connection.execute(statement, params)
    return _row(cursor, cursor.fetchone())


def _read_all(
    connection: Any,
    statement: str,
    params: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    cursor = connection.execute(statement, params)
    return [
        item
        for value in cursor.fetchall()
        if (item := _row(cursor, value)) is not None
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _artifact(
    path: Path,
    *,
    run_id: str,
    media_type: str,
) -> ArtifactRef:
    return ArtifactRef(
        content_sha256=_sha256(path),
        location=str(path),
        producer_run_id=run_id,
        media_type=media_type,
        size_bytes=path.stat().st_size,
    )


def _repository_commit(repository_root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    value = result.stdout.strip().lower()
    if (
        result.returncode == 0
        and len(value) in {40, 64}
        and all(character in "0123456789abcdef" for character in value)
    ):
        return value
    release_commit = repository_root / "RELEASE_COMMIT"
    if release_commit.is_file():
        value = release_commit.read_text(encoding="utf-8").strip().lower()
        if len(value) in {40, 64} and all(
            character in "0123456789abcdef" for character in value
        ):
            return value
    raise ValueError("an immutable repository commit is required")


def _dependency_lock(repository_root: Path) -> Path:
    for name in ("uv.lock", "poetry.lock", "requirements.lock", "pyproject.toml"):
        candidate = repository_root / name
        if candidate.is_file():
            return candidate
    raise ValueError("a repository dependency lock or pyproject.toml is required")


def _candidate_blueprints(
    connection: Any,
    *,
    topic_ids: tuple[str, ...],
    limit: int,
) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    topic_clause = ""
    params: list[Any] = list(_ELIGIBLE_STATUSES)
    if topic_ids:
        topic_clause = (
            " AND eb.topic_id IN ("
            + ",".join("?" for _ in topic_ids)
            + ")"
        )
        params.extend(topic_ids)
    params.append(max(limit * 4, limit))
    placeholders = ",".join("?" for _ in _ELIGIBLE_STATUSES)
    return _read_all(
        connection,
        f"""
        SELECT eb.*, ri.evidence_ids_json AS idea_evidence_ids_json,
               ri.idea_json
        FROM experiment_blueprints eb
        LEFT JOIN research_ideas ri ON ri.id=eb.research_idea_id
        WHERE eb.status IN ({placeholders})
          AND eb.experiment_type NOT IN (
            'strict_lifecycle_request',
            'strict_snapshot_bound'
          )
          {topic_clause}
        ORDER BY
          CASE WHEN eb.tier='smoke_test' THEN 0 ELSE 1 END,
          eb.created_at ASC,
          eb.id ASC
        LIMIT ?
        """,
        tuple(params),
    )


def _blueprint_evidence_ids(row: dict[str, Any]) -> tuple[str, ...]:
    payload = _loads(row.get("blueprint_json"), {})
    candidates: list[Any] = []
    if isinstance(payload, dict):
        for key in ("evidence_ids", "source_evidence_ids"):
            value = payload.get(key)
            if isinstance(value, list):
                candidates.extend(value)
        domain_spec = payload.get("domain_execution_spec")
        if isinstance(domain_spec, dict):
            value = domain_spec.get("evidence_ids")
            if isinstance(value, list):
                candidates.extend(value)
            dataset = domain_spec.get("dataset")
            if isinstance(dataset, dict):
                for case in dataset.get("cases") or []:
                    if isinstance(case, dict) and case.get("evidence_id"):
                        candidates.append(case["evidence_id"])
    idea_evidence = _loads(row.get("idea_evidence_ids_json"), [])
    if isinstance(idea_evidence, list):
        candidates.extend(idea_evidence)
    return tuple(
        dict.fromkeys(
            str(item).strip()
            for item in candidates
            if str(item).strip()
        )
    )


def _is_evidence_integrity_canary(row: dict[str, Any]) -> bool:
    payload = _loads(row.get("blueprint_json"), {})
    explicit_kind = str(payload.get("strict_compile_kind") or "") if isinstance(payload, dict) else ""
    return str(row.get("experiment_type") or "") == "evidence_integrity_canary" or explicit_kind == "evidence_integrity_canary"


def _resolve_evidence(
    connection: Any,
    evidence_id: str,
) -> dict[str, Any] | None:
    chunk = _read_one(
        connection,
        """
        SELECT dc.id AS chunk_id, dc.document_id, dc.text, dc.content_hash,
               sd.normalized_event_id, sd.source_url, sd.title,
               sd.source_type, sd.privacy_scope
        FROM document_chunks dc
        JOIN source_documents sd ON sd.id=dc.document_id
        WHERE dc.id=?
        LIMIT 1
        """,
        (evidence_id,),
    )
    if chunk is None:
        chunk = _read_one(
            connection,
            """
            SELECT dc.id AS chunk_id, dc.document_id, dc.text, dc.content_hash,
                   sd.normalized_event_id, sd.source_url, sd.title,
                   sd.source_type, sd.privacy_scope
            FROM source_documents sd
            JOIN document_chunks dc ON dc.document_id=sd.id
            WHERE sd.id=? OR sd.normalized_event_id=?
            ORDER BY
              CASE WHEN sd.privacy_scope='public' THEN 0 ELSE 1 END,
              dc.chunk_index ASC,
              dc.id ASC
            LIMIT 1
            """,
            (evidence_id, evidence_id),
        )
    if chunk is None:
        return None
    text = str(chunk.get("text") or "")
    normalized_id = str(chunk.get("normalized_event_id") or "").strip()
    return {
        "evidence_id": evidence_id,
        "normalized_event_id": normalized_id,
        "document_id": str(chunk["document_id"]),
        "chunk_id": str(chunk["chunk_id"]),
        "source_url": str(chunk.get("source_url") or ""),
        "title": str(chunk.get("title") or "Untitled evidence"),
        "source_type": str(chunk.get("source_type") or "unknown"),
        "privacy_scope": str(chunk.get("privacy_scope") or "private"),
        "text": text,
        "stored_content_hash": str(chunk.get("content_hash") or ""),
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _resolve_evidence_pack(
    connection: Any,
    evidence_ids: tuple[str, ...],
    *,
    limit: int = 8,
) -> tuple[list[dict[str, Any]], list[str]]:
    resolved: list[dict[str, Any]] = []
    unresolved: list[str] = []
    seen_chunks: set[str] = set()
    for evidence_id in evidence_ids:
        item = _resolve_evidence(connection, evidence_id)
        if item is None:
            unresolved.append(evidence_id)
            continue
        chunk_id = str(item["chunk_id"])
        if chunk_id in seen_chunks:
            continue
        seen_chunks.add(chunk_id)
        resolved.append(item)
        if len(resolved) >= limit * 4:
            break
    public = [
        item for item in resolved if str(item["privacy_scope"]) == "public"
    ]
    selected = public[:limit] if public else resolved[:limit]
    return selected, unresolved


def _dataset_payload(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    reference = {
        str(item["evidence_id"]): {
            "document_id": item["document_id"],
            "chunk_id": item["chunk_id"],
            "source_url": item["source_url"],
            "text_sha256": item["text_sha256"],
        }
        for item in evidence
    }
    observed = dict(evidence[0])
    cases = [
        {
            "id": "observed-intact",
            "expected_valid": True,
            "record": observed,
        },
        {
            "id": "missing-source-url",
            "expected_valid": False,
            "record": {**observed, "source_url": ""},
        },
        {
            "id": "content-hash-mismatch",
            "expected_valid": False,
            "record": {**observed, "text_sha256": "0" * 64},
        },
        {
            "id": "unbound-evidence-id",
            "expected_valid": False,
            "record": {**observed, "evidence_id": "unbound-evidence"},
        },
    ]
    return {
        "schema_version": 1,
        "kind": "frozen_evidence_integrity_canary",
        "reference": reference,
        "cases": cases,
        "provenance": {
            "observed_evidence_ids": [item["evidence_id"] for item in evidence],
            "controlled_mutations": [
                "missing_source_url",
                "content_hash_mismatch",
                "unbound_evidence_id",
            ],
        },
    }


_BASELINE_PROGRAM = """\
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
samples = []
workload_ids = []
for case in payload["cases"]:
    record = case["record"]
    predicted = bool(record.get("title") and record.get("text"))
    samples.append(float(predicted == bool(case["expected_valid"])))
    workload_ids.append(case["id"])
json.dump(
    {
        "evidence_integrity_accuracy": {
            "samples": samples,
            "warmup_runs": 0,
            "repeat_count": 1,
            "workload_ids": workload_ids,
        }
    },
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""


_CANDIDATE_PROGRAM = """\
import hashlib
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
reference = payload["reference"]
samples = []
workload_ids = []
for case in payload["cases"]:
    record = case["record"]
    expected = reference.get(str(record.get("evidence_id") or ""))
    predicted = bool(
        expected
        and record.get("source_url")
        and record.get("document_id") == expected.get("document_id")
        and record.get("chunk_id") == expected.get("chunk_id")
        and record.get("source_url") == expected.get("source_url")
        and record.get("text_sha256") == expected.get("text_sha256")
        and hashlib.sha256(
            str(record.get("text") or "").encode("utf-8")
        ).hexdigest() == expected.get("text_sha256")
    )
    samples.append(float(predicted == bool(case["expected_valid"])))
    workload_ids.append(case["id"])
json.dump(
    {
        "evidence_integrity_accuracy": {
            "samples": samples,
            "warmup_runs": 0,
            "repeat_count": 1,
            "workload_ids": workload_ids,
        }
    },
    open(sys.argv[2], "w", encoding="utf-8"),
    sort_keys=True,
)
"""


def _write_inputs(
    *,
    input_dir: Path,
    evidence: list[dict[str, Any]],
) -> tuple[Path, Path, Path]:
    input_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = input_dir / "dataset.json"
    baseline_path = input_dir / "baseline.py"
    candidate_path = input_dir / "candidate.py"
    dataset_path.write_text(
        json.dumps(
            _dataset_payload(evidence),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    baseline_path.write_text(_BASELINE_PROGRAM, encoding="utf-8")
    candidate_path.write_text(_CANDIDATE_PROGRAM, encoding="utf-8")
    return dataset_path, baseline_path, candidate_path


def _dossier_for_blueprint(
    connection: Any,
    *,
    blueprint: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> tuple[DossierHypothesis, Any]:
    repository = SQLDossierRepository(connection, dialect="sqlite")
    service = DossierService(
        repository,
        actor_type="system",
        actor_id="strict_experiment_request_compiler",
    )
    blueprint_id = str(blueprint["id"])
    evidence_pack_id = hashlib.sha256(
        "\0".join(
            f"{item['evidence_id']}:{item['document_id']}:{item['chunk_id']}"
            for item in evidence
        ).encode("utf-8")
    ).hexdigest()[:12]
    slug = re.sub(
        r"[^a-z0-9]+",
        "-",
        f"experiment-{blueprint_id}-{evidence_pack_id}".lower(),
    ).strip("-")
    dossier = repository.get_by_slug(slug)
    privacy_scope = (
        "public"
        if all(item["privacy_scope"] == "public" for item in evidence)
        else "private"
    )
    if dossier is None:
        dossier = service.create(
            slug=slug,
            title=str(blueprint.get("title") or "Evidence integrity experiment"),
            thesis=(
                "A frozen, typed evidence binding should outperform a surface-only "
                "validator on controlled provenance mutations."
            ),
            priority="p0",
            privacy_scope=privacy_scope,
            primary_topic_id=str(blueprint["topic_id"]),
            maturity="experiment_canary",
            raw={
                "source_blueprint_id": blueprint_id,
                "scope": "implementation_sub_hypothesis",
            },
        )
    attached_ids: list[str] = []
    for item in evidence:
        evidence_id = str(item["evidence_id"])
        service.attach_evidence(
            dossier.id,
            evidence_id=evidence_id,
            evidence_type="document_chunk",
            ref_type="source_document",
            ref_id=str(item["document_id"]),
            source_document_id=str(item["document_id"]),
            document_chunk_id=str(item["chunk_id"]),
            relation_type="supports",
            claim_type="fact",
            confidence=0.95,
            privacy_scope=str(item["privacy_scope"]),
            raw={
                "source_blueprint_id": blueprint_id,
                "source_url": item["source_url"],
                "text_sha256": item["text_sha256"],
            },
        )
        attached_ids.append(evidence_id)
    now = utc_now()
    hypothesis_id = _stable_id(
        "dossier_hypothesis",
        blueprint_id,
        evidence_pack_id,
    )
    hypothesis = DossierHypothesis(
        id=hypothesis_id,
        dossier_id=dossier.id,
        question_id=None,
        title="Typed evidence integrity canary",
        statement=(
            "Exact evidence id, document, chunk, URL, and content-hash binding "
            "improves provenance mutation detection over surface validation."
        ),
        status="active",
        confidence=0.6,
        falsification_criteria=(
            f"candidate {_METRIC_NAME} improvement below "
            f"{_PROMOTION_THRESHOLD:.2f}"
        ),
        evidence_ids=tuple(attached_ids),
        version=1,
        created_at=now,
        updated_at=now,
        raw={
            "source_blueprint_id": blueprint_id,
            "scope": "infrastructure_canary_not_domain_claim_validation",
        },
    )
    hypothesis = repository.add_hypothesis(hypothesis)
    snapshot = service.snapshot(dossier.id)
    return hypothesis, snapshot


def _request(
    *,
    connection: Any,
    run_id: str,
    blueprint: dict[str, Any],
    evidence: list[dict[str, Any]],
    input_dir: Path,
    repository_root: Path,
) -> ExperimentLifecycleRequest:
    dataset_path, baseline_path, candidate_path = _write_inputs(
        input_dir=input_dir,
        evidence=evidence,
    )
    hypothesis, snapshot = _dossier_for_blueprint(
        blueprint=blueprint,
        connection=connection,
        evidence=evidence,
    )
    workload_ids = (
        "observed-intact",
        "missing-source-url",
        "content-hash-mismatch",
        "unbound-evidence-id",
    )
    privacy_class = (
        "public"
        if all(item["privacy_scope"] == "public" for item in evidence)
        else "private"
    )
    dataset = DatasetManifest(
        manifest_id=_stable_id("dataset_manifest", str(blueprint["id"])),
        name="Frozen observed evidence with controlled provenance mutations",
        inputs=(
            DatasetInput(
                logical_name="dataset.json",
                artifact=_artifact(
                    dataset_path,
                    run_id=run_id,
                    media_type="application/json",
                ),
            ),
        ),
        license_id="private-research-provenance-scoped",
        privacy_class=privacy_class,
        split_definition="complete enumeration of one intact and three mutated cases",
        sampling_method="deterministic controlled mutation canary",
        generation_provenance=(
            "Observed source document chunks were frozen before deterministic "
            "provenance-field mutations were introduced."
        ),
        provenance_kind="generated_perturbation",
        workload_ids=workload_ids,
    )
    environment = EnvironmentManifest(
        manifest_id=_stable_id("environment_manifest", str(blueprint["id"])),
        git_commit=_repository_commit(repository_root),
        dependency_lock=_artifact(
            _dependency_lock(repository_root),
            run_id=run_id,
            media_type="text/plain",
        ),
        runtime="python3-stdlib",
        platform=f"{platform.system().lower()}-{platform.machine().lower()}",
        environment_variables=(("PYTHONHASHSEED", "0"),),
    )
    command = ("python", "{source}", "{dataset_dir}/dataset.json", "{metrics_path}")
    baseline = VariantManifest(
        variant_id=_stable_id("baseline_variant", str(blueprint["id"])),
        artifact=_artifact(
            baseline_path,
            run_id=run_id,
            media_type="text/x-python",
        ),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = VariantManifest(
        variant_id=_stable_id("candidate_variant", str(blueprint["id"])),
        artifact=_artifact(
            candidate_path,
            run_id=run_id,
            media_type="text/x-python",
        ),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    return ExperimentLifecycleRequest(
        contract_run_id=run_id,
        topic_id=str(blueprint["topic_id"]),
        source_snapshot_id=str(snapshot.id),
        source_snapshot_sha256=str(snapshot.content_sha256),
        hypothesis=hypothesis,
        tier="smoke_test",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=(
            MetricSpec(
                name=_METRIC_NAME,
                direction="higher_is_better",
                unit="proportion",
                aggregation="mean",
                baseline_value=0.25,
                tolerance=0.0,
                minimum_samples=len(workload_ids),
                uncertainty_method="normal_95",
                confidence_level=0.95,
                promotion_threshold=_PROMOTION_THRESHOLD,
                role="promotion",
            ),
        ),
        budget=ComputeBudget(
            cpu_cores=1,
            gpu_count=0,
            memory_mb=256,
            disk_mb=64,
            wall_time_seconds=10,
            max_processes=4,
            network_allowed=False,
            max_cost_usd=0.0,
        ),
        validation_command=("getinfo-validate-metrics-v1",),
        safety_approval_class="local_bounded",
    )


def _mark_source_status(
    connection: Any,
    *,
    blueprint_id: str,
    status: str,
    blocker: str | None = None,
) -> None:
    row = _read_one(
        connection,
        "SELECT blueprint_json FROM experiment_blueprints WHERE id=?",
        (blueprint_id,),
    )
    payload = _loads(row.get("blueprint_json") if row else None, {})
    if not isinstance(payload, dict):
        payload = {}
    if blocker:
        payload["strict_compile_blocker"] = blocker
    else:
        payload.pop("strict_compile_blocker", None)
    connection.execute(
        """
        UPDATE experiment_blueprints
        SET status=?, blueprint_json=?, updated_at=?
        WHERE id=?
        """,
        (
            status,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            utc_now(),
            blueprint_id,
        ),
    )
    connection.commit()


def _record_domain_compile_block(
    connection: Any,
    *,
    run_id: str,
    blueprint: dict[str, Any],
    artifact_dir: Path,
    reason: str,
) -> str:
    """Project an honest, topic-bound blueprint validation into analysis context."""

    blueprint_id = str(blueprint["id"])
    topic_id = str(blueprint["topic_id"])
    experiment_run_id = _stable_id(
        "domain_compile_validation",
        run_id,
        blueprint_id,
    )
    evidence_ids = list(_blueprint_evidence_ids(blueprint))
    now = utc_now()
    payload = _loads(blueprint.get("blueprint_json"), {})
    if not isinstance(payload, dict):
        payload = {}
    receipt = {
        "schema_version": 1,
        "kind": "domain_execution_request_compilation",
        "run_id": run_id,
        "topic_id": topic_id,
        "source_blueprint_id": blueprint_id,
        "status": "blocked",
        "reason": reason,
        "measurement_class": "blueprint_validation",
        "evidence_ids": evidence_ids,
        "at": now,
    }
    receipt_dir = artifact_dir / "domain-experiment-request-validations"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = receipt_dir / f"{blueprint_id}.json"
    write_json(receipt_path, receipt)
    connection.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES (?, ?, NULL, ?, 'blocked', 'domain_execution_request_compilation',
                ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          status='blocked',
          title=excluded.title,
          plan_json=excluded.plan_json,
          finished_at=excluded.finished_at,
          raw_json=excluded.raw_json
        """,
        (
            experiment_run_id,
            run_id,
            topic_id,
            str(blueprint.get("title") or "Domain experiment request"),
            json.dumps(
                {
                    **payload,
                    "execution": {
                        "measurement_class": "blueprint_validation",
                        "status": "blocked",
                        "blocker": reason,
                    },
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            now,
            now,
            json.dumps(
                {
                    **receipt,
                    "receipt_path": str(receipt_path),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    evaluation_id = _stable_id("domain_compile_evaluation", experiment_run_id)
    connection.execute(
        """
        INSERT INTO result_evaluations
          (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
        VALUES (?, ?, 'blocked', ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          status='blocked',
          metric_json=excluded.metric_json,
          finding=excluded.finding,
          raw_json=excluded.raw_json,
          created_at=excluded.created_at
        """,
        (
            evaluation_id,
            experiment_run_id,
            json.dumps(
                {
                    "measurement_class": "blueprint_validation",
                    "run_id": run_id,
                    "topic_id": topic_id,
                    "evidence_ids": evidence_ids,
                    "compile_blocker": reason,
                    "receipt_path": str(receipt_path),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            f"Domain experiment request remains blocked: {reason}",
            json.dumps(receipt, ensure_ascii=False, sort_keys=True),
            now,
        ),
    )
    artifact_id = _stable_id("domain_compile_artifact", experiment_run_id)
    connection.execute(
        """
        INSERT INTO experiment_artifacts
          (id, experiment_run_id, artifact_type, uri, content_sha256, raw_json,
           created_at)
        VALUES (?, ?, 'domain_compile_validation_json', ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          raw_json=excluded.raw_json,
          created_at=excluded.created_at
        """,
        (
            artifact_id,
            experiment_run_id,
            str(receipt_path),
            _sha256(receipt_path),
            json.dumps(receipt, ensure_ascii=False, sort_keys=True),
            now,
        ),
    )
    connection.commit()
    return experiment_run_id


def prepare_strict_experiment_requests(
    connection: Any,
    *,
    run_id: str,
    artifact_dir: Path,
    repository_root: Path,
    limit: int = 10,
    topic_ids: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    """Compile small evidence-backed blueprints into strict lifecycle requests."""

    explicit_topic_scope = topic_ids is not None
    selected_topics = tuple(
        dict.fromkeys(
            str(item).strip()
            for item in (topic_ids or ())
            if str(item).strip()
        )
    )
    artifact_dir = Path(artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "strict-experiment-request-preparation.jsonl"
    if explicit_topic_scope and not selected_topics:
        summary = {
            "status": "blocked",
            "run_id": run_id,
            "prepared_request_count": 0,
            "ready_count": 0,
            "experiment_count": 0,
            "benchmark_experiment_count": 0,
            "deferred_count": 0,
            "blocked_count": 1,
            "request_ids": [],
            "source_blueprint_ids": [],
            "selected_topic_ids": [],
            "blockers": [
                {"blueprint_id": None, "reason": "empty_topic_scope"}
            ],
        }
        write_json(
            artifact_dir / "strict-experiment-request-preparation.json",
            summary,
        )
        append_jsonl(
            trace_path,
            {
                "event": "strict_experiment_request.batch_completed",
                **summary,
                "at": utc_now(),
            },
        )
        return summary
    rows = _candidate_blueprints(
        connection,
        topic_ids=selected_topics,
        limit=max(0, int(limit)),
    )
    prepared_ids: list[str] = []
    source_ids: list[str] = []
    blockers: list[dict[str, Any]] = []
    deferred_count = 0
    for row in rows:
        if len(prepared_ids) >= max(0, int(limit)):
            break
        blueprint_id = str(row["id"])
        if str(row.get("tier") or "") not in _EXECUTABLE_TIERS:
            deferred_count += 1
            continue
        is_canary = _is_evidence_integrity_canary(row)
        blueprint_payload = _loads(row.get("blueprint_json"), {})
        domain_spec = (
            blueprint_payload.get("domain_execution_spec")
            if isinstance(blueprint_payload, dict)
            else None
        )
        if not is_canary and not isinstance(domain_spec, dict):
            reason = "domain_execution_request_required"
            blockers.append({"blueprint_id": blueprint_id, "reason": reason})
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
                blocker=reason,
            )
            validation_id = _record_domain_compile_block(
                connection,
                run_id=run_id,
                blueprint=row,
                artifact_dir=artifact_dir,
                reason=reason,
            )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_request.domain_build_required",
                    "run_id": run_id,
                    "source_blueprint_id": blueprint_id,
                    "validation_experiment_run_id": validation_id,
                    "at": utc_now(),
                },
            )
            continue
        evidence_ids = _blueprint_evidence_ids(row)
        evidence, unresolved = _resolve_evidence_pack(connection, evidence_ids)
        if not evidence:
            reason = "no_resolved_source_document_chunks"
            blockers.append(
                {
                    "blueprint_id": blueprint_id,
                    "reason": reason,
                    "unresolved_evidence_ids": unresolved[:20],
                }
            )
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
                blocker=reason,
            )
            if not is_canary:
                _record_domain_compile_block(
                    connection,
                    run_id=run_id,
                    blueprint=row,
                    artifact_dir=artifact_dir,
                    reason=reason,
                )
            continue
        try:
            input_dir = artifact_dir / "strict-request-inputs" / blueprint_id
            if is_canary:
                request = _request(
                    connection=connection,
                    run_id=run_id,
                    blueprint=row,
                    evidence=evidence,
                    input_dir=input_dir,
                    repository_root=Path(repository_root),
                )
            else:
                request = build_domain_lifecycle_request(
                    connection,
                    run_id=run_id,
                    blueprint=row,
                    spec=domain_spec,
                    evidence=evidence,
                    input_dir=input_dir,
                    repository_root=Path(repository_root),
                )
            request_id = stage_experiment_lifecycle_request(
                connection,
                request,
                source_blueprint_id=blueprint_id,
            )
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compiled",
            )
            prepared_ids.append(request_id)
            source_ids.append(blueprint_id)
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_request.prepared",
                    "run_id": run_id,
                    "source_blueprint_id": blueprint_id,
                    "request_id": request_id,
                    "evidence_ids": [
                        str(item["evidence_id"]) for item in evidence
                    ],
                    "unresolved_evidence_ids": unresolved,
                    "at": utc_now(),
                },
            )
        except UnsafeDomainExecutionSpecError as exc:
            reason = f"unsafe_domain_execution_spec:{str(exc)[:400]}"
            blockers.append({"blueprint_id": blueprint_id, "reason": reason})
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
                blocker=reason,
            )
            validation_id = _record_domain_compile_block(
                connection,
                run_id=run_id,
                blueprint=row,
                artifact_dir=artifact_dir,
                reason=reason,
            )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_request.domain_spec_rejected",
                    "run_id": run_id,
                    "source_blueprint_id": blueprint_id,
                    "validation_experiment_run_id": validation_id,
                    "reason": reason,
                    "at": utc_now(),
                },
            )
        except DomainExecutionSpecError as exc:
            reason = str(exc)[:400]
            if not reason.startswith("domain_execution_spec_blocked:"):
                reason = f"invalid_domain_execution_spec:{reason}"
            blockers.append({"blueprint_id": blueprint_id, "reason": reason})
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
                blocker=reason,
            )
            validation_id = _record_domain_compile_block(
                connection,
                run_id=run_id,
                blueprint=row,
                artifact_dir=artifact_dir,
                reason=reason,
            )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_request.domain_spec_blocked",
                    "run_id": run_id,
                    "source_blueprint_id": blueprint_id,
                    "validation_experiment_run_id": validation_id,
                    "reason": reason,
                    "at": utc_now(),
                },
            )
        except Exception as exc:
            reason = f"{type(exc).__name__}: {str(exc)[:400]}"
            blockers.append(
                {
                    "blueprint_id": blueprint_id,
                    "reason": reason,
                }
            )
            _mark_source_status(
                connection,
                blueprint_id=blueprint_id,
                status="strict_compile_blocked",
                blocker=reason,
            )
            if not is_canary:
                _record_domain_compile_block(
                    connection,
                    run_id=run_id,
                    blueprint=row,
                    artifact_dir=artifact_dir,
                    reason=reason,
                )
            append_jsonl(
                trace_path,
                {
                    "event": "strict_experiment_request.blocked",
                    "run_id": run_id,
                    "source_blueprint_id": blueprint_id,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:400],
                    "at": utc_now(),
                },
            )
    status = (
        "pass"
        if prepared_ids
        else "blocked"
        if blockers
        else "idle"
    )
    summary = {
        "status": status,
        "run_id": run_id,
        "prepared_request_count": len(prepared_ids),
        "ready_count": len(prepared_ids),
        "experiment_count": len(prepared_ids),
        "benchmark_experiment_count": len(prepared_ids),
        "deferred_count": deferred_count,
        "blocked_count": len(blockers),
        "request_ids": prepared_ids,
        "source_blueprint_ids": source_ids,
        "selected_topic_ids": list(selected_topics),
        "blockers": blockers,
    }
    write_json(
        artifact_dir / "strict-experiment-request-preparation.json",
        summary,
    )
    append_jsonl(
        trace_path,
        {
            "event": "strict_experiment_request.batch_completed",
            **summary,
            "at": utc_now(),
        },
    )
    return summary


__all__ = ["prepare_strict_experiment_requests"]
