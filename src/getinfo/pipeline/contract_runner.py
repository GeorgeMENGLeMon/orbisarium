from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from getinfo.collectors.market_data import collect_market_data
from getinfo.collectors.manual_clipper import (
    ingest_manual_clipper_notes,
    paths_from_environment,
)
from getinfo.collectors.official_pipeline import collect_official_plan_events
from getinfo.collectors.papers import collect_paper_sources
from getinfo.collectors.personal_feeds import collect_personal_feed_sources
from getinfo.collectors.people_graph_collector import collect_people_graph
from getinfo.collectors.private_browser_feeds import collect_private_browser_feeds
from getinfo.collectors.source_coverage import collect_source_coverage
from getinfo.collectors.x_sources import collect_x_sources
from getinfo.dossiers.golden_runtime import finalize_golden_dossier_run
from getinfo.dossiers.topic_sync import (
    sync_active_topics_to_dossiers,
    sync_topic_to_dossier,
)
from getinfo.foresight.candidate_promotion import promote_foresight_candidates
from getinfo.harness.formal_review_executor import (
    build_production_formal_revision_executor,
)
from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.intelligence.daily_heavy import run_daily_heavy_analysis
from getinfo.intelligence.document_grounding import backfill_publication_fulltexts, ensure_source_documents
from getinfo.intelligence.autoresearch_metrics import observe_autoresearch_metrics
from getinfo.intelligence.autoresearch_mutations import propose_autoresearch_mutations
from getinfo.intelligence.autoresearch_patch_execution import (
    dispatch_autoresearch_patch_executions,
    evaluate_autoresearch_candidate_patches,
    execute_autoresearch_candidate_patches,
    prepare_autoresearch_candidate_patches,
    preflight_autoresearch_patch_executions,
)
from getinfo.intelligence.autoresearch_patch_bundles import bundle_autoresearch_patches
from getinfo.intelligence.autoresearch_patch_planner import plan_autoresearch_patches
from getinfo.intelligence.autoresearch_recommender import recommend_autoresearch_tasks
from getinfo.experiments.production import run_strict_experiment_lifecycles
from getinfo.experiments.request_compiler import (
    prepare_strict_experiment_requests,
)
from getinfo.intelligence.exploration_loop import (
    hydrate_registered_expert_corpus,
    run_exploration_loop,
)
from getinfo.intelligence.exploration_scheduler import schedule_exploration_backlog
from getinfo.intelligence.information_neurons import build_information_neurons
from getinfo.intelligence.opportunity_events import (
    audit_opportunity_events,
    expand_opportunity_events,
)
from getinfo.intelligence.research_blackboard import compile_research_blackboard, schedule_blackboard_exploration_tasks
from getinfo.intelligence.research_expansion import run_research_expansion
from getinfo.intelligence.research_action_loop import run_research_action_loop
from getinfo.intelligence.research_institute_loop import run_research_institute_loop
from getinfo.intelligence.research_invention import run_research_invention
from getinfo.intelligence.signal_promotion import (
    latest_analysis_run_id,
    promote_analysis_ready_signals,
)
from getinfo.intelligence.skill_factory import run_skill_factory_loop
from getinfo.intelligence.source_universe import plan_source_universe_coverage
from getinfo.intelligence.topics import assign_topics_and_backfill
from getinfo.integrations.zotero import export_dossier_papers_to_zotero
from getinfo.codex_supervisor.runner import run_codex_exec
from getinfo.pipeline.preflight import PreflightError, run_preflight
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.llm_rerank import rerank_with_codex
from getinfo.ranking.ranker import score_candidates
from getinfo.reporting.family import build_report_family
from getinfo.reporting.source_health import build_source_health_summary
from getinfo.runtime.db import (
    ensure_sqlite_cache_from_postgres,
    init_runtime_database,
    mirror_sqlite_to_postgres,
)
from getinfo.runtime.context import RuntimeContext
from getinfo.runtime.expert_corpus_activation import (
    run_expert_corpus_activation,
    run_expert_corpus_audit,
)
from getinfo.runtime.exploration_task_hygiene import normalize_exploration_task_queries_conn
from getinfo.runtime.source_registry_promotion_apply import apply_source_registry_promotion
from getinfo.runtime.source_registry_promotion_smoke import run_source_registry_promotion_smoke
from getinfo.sources.dispatcher import (
    AdaptiveSourceDispatcher,
    DispatchBudget,
    SourceAttemptOutcome,
)
from getinfo.runtime.state import (
    export_capsule_to_runtime_state,
    import_runtime_state_to_capsule,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources
from getinfo.studyos.draft_queue import (
    export_dossiers_to_studyos,
    export_reports_to_studyos,
)
from getinfo.utils import append_jsonl, load_data, new_run_id, run_dir, utc_now, write_json


_TRACE_LIST_LIMIT = 100
_TRACE_PREVIEW_ITEMS = 5
_TRACE_TEXT_LIMIT = 4_000
_STEP_RECEIPT_VERSION = 1
_EXECUTION_FINGERPRINT_DIRS = (
    "src/getinfo",
    "config",
    "harness",
    ".codex/skills",
)


def _compact_trace_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _compact_trace_value(item) for key, item in value.items()}
    if isinstance(value, list):
        if len(value) > _TRACE_LIST_LIMIT:
            return {
                "count": len(value),
                "preview": [_compact_trace_value(item) for item in value[:_TRACE_PREVIEW_ITEMS]],
                "truncated": True,
            }
        return [_compact_trace_value(item) for item in value]
    if isinstance(value, str) and len(value) > _TRACE_TEXT_LIMIT:
        return {
            "characters": len(value),
            "preview": value[:_TRACE_TEXT_LIMIT],
            "truncated": True,
        }
    return value


def _required_result_minimum_failures(
    result: dict[str, Any],
    requirements: Any,
) -> list[dict[str, Any]]:
    if not requirements:
        return []
    if not isinstance(requirements, dict):
        raise ValueError("required_result_minimums must be an object")
    failures: list[dict[str, Any]] = []
    for raw_path, raw_minimum in requirements.items():
        field = str(raw_path).strip()
        if not field:
            raise ValueError("required_result_minimums contains an empty field")
        if isinstance(raw_minimum, bool):
            raise ValueError(f"required result minimum must be numeric: {field}")
        try:
            minimum = float(raw_minimum)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"required result minimum must be numeric: {field}") from exc
        current: Any = result
        for part in field.split("."):
            if not isinstance(current, dict) or part not in current:
                current = None
                break
            current = current[part]
        if isinstance(current, bool):
            actual = None
        else:
            try:
                actual = float(current) if current is not None else None
            except (TypeError, ValueError):
                actual = None
        if actual is None:
            failures.append(
                {
                    "field": field,
                    "actual": None,
                    "minimum": minimum,
                    "reason": "missing_or_non_numeric",
                }
            )
        elif actual < minimum:
            failures.append(
                {
                    "field": field,
                    "actual": actual,
                    "minimum": minimum,
                    "reason": "below_minimum",
                }
            )
    return failures


def _runtime_state_import_projection(contract: dict[str, Any]) -> dict[str, Any] | None:
    runtime_state = contract.get("runtime_state")
    if runtime_state is None:
        return None
    if not isinstance(runtime_state, dict):
        raise ValueError("contract runtime_state must be a mapping")
    projection = runtime_state.get("import_projection")
    if projection is None:
        return None
    if not isinstance(projection, dict):
        raise ValueError("contract runtime_state.import_projection must be a mapping")
    return projection


def _step_result_slug(step_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", step_id).strip("-._") or "step"


def _append_step_completed(
    *,
    trace_path: Path,
    artifact_dir: Path,
    step_id: str,
    result: dict[str, Any],
    step_index: int | None = None,
) -> dict[str, Any]:
    detail_name = f"{_step_result_slug(step_id)}.json"
    if step_index is not None:
        detail_name = f"{step_index:03d}-{detail_name}"
    detail_path = artifact_dir / "step-results" / detail_name
    write_json(detail_path, result)
    detail_bytes = detail_path.read_bytes()
    compact = _compact_trace_value(result)
    if not isinstance(compact, dict):
        compact = {"value": compact}
    compact.update(
        {
            "_detail_artifact": str(detail_path.relative_to(artifact_dir)),
            "_detail_bytes": len(detail_bytes),
            "_detail_sha256": hashlib.sha256(detail_bytes).hexdigest(),
        }
    )
    append_jsonl(
        trace_path,
        {
            "event": "step.completed",
            "step_id": step_id,
            "result": compact,
            "at": utc_now(),
        },
    )
    return compact


def _execution_fingerprint(*, root: Path, contract_path: Path, contract: dict[str, Any]) -> str:
    """Hash code and repo-local configuration that can change step semantics."""

    digest = hashlib.sha256()
    digest.update(f"getinfo-step-receipt-v{_STEP_RECEIPT_VERSION}\n".encode())
    digest.update(json.dumps(contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
    digest.update(b"\n")
    if contract_path.is_file():
        digest.update(b"contract-file\0")
        digest.update(contract_path.read_bytes())
    for relative_root in _EXECUTION_FINGERPRINT_DIRS:
        base = root / relative_root
        if not base.exists():
            continue
        for path in sorted(item for item in base.rglob("*") if item.is_file() and "__pycache__" not in item.parts):
            relative = path.relative_to(root).as_posix()
            digest.update(relative.encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    for relative in ("pyproject.toml", "requirements.txt", "requirements-dev.txt"):
        path = root / relative
        if path.is_file():
            digest.update(relative.encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _step_input_fingerprint(
    *,
    execution_sha256: str,
    contract_id: str,
    step: dict[str, Any],
    step_index: int,
    dry_run: bool,
    runtime_profile,
) -> str:
    payload = {
        "version": _STEP_RECEIPT_VERSION,
        "execution_sha256": execution_sha256,
        "contract_id": contract_id,
        "step_index": step_index,
        "step": step,
        "dry_run": dry_run,
        "runtime_profile": runtime_profile.name,
        "runtime_capabilities": runtime_profile.capabilities,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _step_receipt_path(artifact_dir: Path, *, step_index: int, step_id: str) -> Path:
    return artifact_dir / "step-receipts" / f"{step_index:03d}-{_step_result_slug(step_id)}.json"


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _result_allows_resume_receipt(
    result: dict[str, Any],
    *,
    step: dict[str, Any] | None = None,
) -> bool:
    status = str(result.get("status") or "pass").strip().lower()
    if status.startswith(("fail", "error", "timeout", "interrupt")):
        return False
    if status.startswith("block"):
        explicitly_resumable = {
            str(item).strip().lower()
            for item in (step or {}).get("resumable_result_statuses", [])
            if str(item).strip()
        }
        return status in explicitly_resumable
    return status not in {"skipped_missing_credentials", "skipped_provider_unavailable"}


def _declared_output_files_error(
    result: dict[str, Any],
    *,
    prefix: str,
) -> str | None:
    outputs = result.get("output_files")
    if outputs is None:
        return None
    if not isinstance(outputs, list):
        return f"{prefix}_output_files_malformed"
    for item in outputs:
        if not isinstance(item, dict) or not item.get("path"):
            return f"{prefix}_output_file_receipt_malformed"
        path = Path(str(item["path"])).expanduser()
        if not path.is_file():
            return f"{prefix}_output_file_missing"
        expected_size = item.get("size_bytes")
        if expected_size is not None and path.stat().st_size != int(expected_size):
            return f"{prefix}_output_file_size_mismatch"
        expected_sha256 = str(item.get("sha256") or "")
        if expected_sha256:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected_sha256:
                return f"{prefix}_output_file_sha256_mismatch"
    return None


def _trace_result_allows_explicit_resume(
    result: dict[str, Any],
    step: dict[str, Any],
) -> bool:
    if not _result_allows_resume_receipt(result, step=step):
        return False
    required_statuses = {
        str(item).strip().lower()
        for item in step.get("required_result_statuses", [])
        if str(item).strip()
    }
    actual_status = str(result.get("status") or "pass").strip().lower()
    if required_statuses and actual_status not in required_statuses:
        return False
    return not _required_result_minimum_failures(
        result,
        step.get("required_result_minimums"),
    )


def _write_step_receipt(
    *,
    artifact_dir: Path,
    contract_id: str,
    step: dict[str, Any],
    step_index: int,
    step_id: str,
    input_sha256: str,
    completion: dict[str, Any],
) -> Path:
    receipt_path = _step_receipt_path(artifact_dir, step_index=step_index, step_id=step_id)
    _write_json_atomic(
        receipt_path,
        {
            "schema_version": _STEP_RECEIPT_VERSION,
            "status": "completed",
            "contract_id": contract_id,
            "step_index": step_index,
            "step_id": step_id,
            "step_type": step.get("type"),
            "input_sha256": input_sha256,
            "result_artifact": completion["_detail_artifact"],
            "result_sha256": completion["_detail_sha256"],
            "completed_at": utc_now(),
        },
    )
    return receipt_path


def _load_valid_step_receipt(
    *,
    artifact_dir: Path,
    contract_id: str,
    step: dict[str, Any],
    step_index: int,
    step_id: str,
    input_sha256: str,
    ignore_input_sha256: bool = False,
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any] | None]:
    receipt_path = _step_receipt_path(artifact_dir, step_index=step_index, step_id=step_id)
    if not receipt_path.exists():
        return None, None, None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "receipt_unreadable", None
    expected = {
        "schema_version": _STEP_RECEIPT_VERSION,
        "status": "completed",
        "contract_id": contract_id,
        "step_index": step_index,
        "step_id": step_id,
    }
    if not ignore_input_sha256:
        expected["input_sha256"] = input_sha256
    for key, value in expected.items():
        if receipt.get(key) != value:
            return None, f"receipt_{key}_mismatch", receipt
    relative_result = str(receipt.get("result_artifact") or "")
    if not relative_result:
        return None, "receipt_result_missing", receipt
    result_path = (artifact_dir / relative_result).resolve()
    try:
        result_path.relative_to(artifact_dir.resolve())
    except ValueError:
        return None, "receipt_result_outside_artifact_dir", receipt
    try:
        result_bytes = result_path.read_bytes()
        result = json.loads(result_bytes)
    except (OSError, json.JSONDecodeError):
        return None, "receipt_result_unreadable", receipt
    if hashlib.sha256(result_bytes).hexdigest() != receipt.get("result_sha256"):
        return None, "receipt_result_sha256_mismatch", receipt
    if not isinstance(result, dict):
        return None, "receipt_result_not_mapping", receipt
    if not _result_allows_resume_receipt(result, step=step):
        return None, "receipt_result_not_resumable", receipt
    output_error = _declared_output_files_error(result, prefix="receipt")
    if output_error:
        return None, output_error, receipt
    return result, None, receipt


def _load_trace_verified_step_result(
    *,
    artifact_dir: Path,
    step_index: int,
    step_id: str,
) -> tuple[dict[str, Any] | None, str | None]:
    relative_result = (
        Path("step-results")
        / f"{step_index:03d}-{_step_result_slug(step_id)}.json"
    )
    result_path = artifact_dir / relative_result
    try:
        result_bytes = result_path.read_bytes()
        result = json.loads(result_bytes)
    except (OSError, json.JSONDecodeError):
        return None, "trace_result_unreadable"
    if not isinstance(result, dict):
        return None, "trace_result_not_mapping"
    result_sha256 = hashlib.sha256(result_bytes).hexdigest()
    trace_path = artifact_dir / "trace.jsonl"
    try:
        trace_lines = trace_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, "trace_unreadable"
    for line in reversed(trace_lines):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        compact = event.get("result")
        if (
            event.get("event") == "step.completed"
            and event.get("step_id") == step_id
            and isinstance(compact, dict)
            and compact.get("_detail_artifact") == relative_result.as_posix()
            and compact.get("_detail_sha256") == result_sha256
        ):
            output_error = _declared_output_files_error(result, prefix="trace")
            if output_error:
                return None, output_error
            return result, None
    return None, "trace_result_sha256_unverified"


def _record_run(conn: sqlite3.Connection, run_id: str, contract_id: str, status: str, artifact_dir: Path) -> None:
    conn.execute(
        """
        INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          contract_id=excluded.contract_id,
          status=excluded.status,
          artifact_dir=excluded.artifact_dir,
          finished_at=NULL
        """,
        (run_id, contract_id, status, utc_now(), str(artifact_dir)),
    )
    conn.commit()


def _finish_run(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute(
        "UPDATE runs SET status = ?, finished_at = ? WHERE id = ?",
        (status, utc_now(), run_id),
    )
    conn.commit()


def _finish_bootstrap_failure(
    *,
    capsule: Path,
    root: Path,
    run_id: str,
    contract_id: str,
    status: str,
    artifact_dir: Path,
    trace_path: Path,
) -> dict[str, Any]:
    with sqlite3.connect(capsule) as conn:
        sync_sources(conn, root / "config/sources-registry.yaml")
        sync_people(conn, root / "config/people-registry.yaml")
        _record_run(conn, run_id, contract_id, "running", artifact_dir)
        _finish_run(conn, run_id, status)
    summary = {
        "run_id": run_id,
        "status": status,
        "artifact_dir": str(artifact_dir),
        "trace_path": str(trace_path),
    }
    write_json(artifact_dir / "summary.json", summary)
    append_jsonl(trace_path, {"event": "run.finished", **summary, "at": utc_now()})
    return summary


def _update_source_health(conn: sqlite3.Connection, source_id: str, run_id: str, ok: bool) -> None:
    field = "success_count" if ok else "failure_count"
    conn.execute(
        f"""
        INSERT INTO source_health (source_id, {field}, last_status, last_run_id, updated_at)
        VALUES (?, 1, ?, ?, ?)
        ON CONFLICT(source_id) DO UPDATE SET
          {field} = {field} + 1,
          last_status = excluded.last_status,
          last_run_id = excluded.last_run_id,
          updated_at = excluded.updated_at
        """,
        (source_id, "pass" if ok else "fail", run_id, utc_now()),
    )
    conn.commit()


def _record_collector_results(conn: sqlite3.Connection, run_id: str, result: dict[str, Any]) -> None:
    successful_statuses = {
        "pass",
        "passed",
        "success",
        "healthy",
        "healthy_new",
        "healthy_updated",
        "healthy_unchanged",
    }
    for source_result in result.get("sources", []):
        source_id = source_result.get("source_id")
        if not source_id:
            continue
        source_status = str(
            source_result.get("health_status")
            or source_result.get("status")
            or ""
        ).strip().lower()
        _update_source_health(
            conn,
            source_id,
            run_id,
            source_status in successful_statuses,
        )


_SOURCE_COVERAGE_COUNT_FIELDS = (
    "event_count",
    "event_source_count",
    "failed_source_count",
    "capture_receipt_count",
    "successful_capture_receipt_count",
    "failed_capture_receipt_count",
    "skipped_capture_receipt_count",
    "duplicate_capture_receipt_count",
    "discovered_count",
    "attempted_capture_count",
    "rejected_count",
    "new_document_count",
    "updated_document_count",
    "unchanged_document_count",
    "full_capture_ok_count",
    "normalized_events_created",
)


def _complete_source_coverage_dispatch(
    conn: sqlite3.Connection,
    *,
    dispatch_result: dict[str, Any],
    collection_result: dict[str, Any],
    collect_started: float,
) -> dict[str, Any]:
    source_rows = [
        item
        for item in collection_result.get("sources", [])
        if isinstance(item, dict) and item.get("source_id")
    ]
    per_source_duration_ms = int(
        max(0.0, time.monotonic() - collect_started) * 1000
        / max(1, len(source_rows))
    )
    return AdaptiveSourceDispatcher(conn).complete(
        batch_id=str(dispatch_result.get("batch_id") or ""),
        outcomes=tuple(
            SourceAttemptOutcome(
                source_id=str(item["source_id"]),
                status=str(
                    item.get("health_status")
                    or item.get("status")
                    or "failed_transport_or_capture"
                ),
                request_count=int(item.get("attempted_capture_count") or 0),
                duration_ms=per_source_duration_ms,
                bytes_received=int(item.get("bytes_received") or 0),
                new_document_count=int(item.get("new_document_count") or 0),
                updated_document_count=int(item.get("updated_document_count") or 0),
                unchanged_document_count=int(item.get("unchanged_document_count") or 0),
                error_type=(str(item.get("error")) if item.get("error") else None),
                raw={"collector_result": item},
            )
            for item in source_rows
        ),
        now=datetime.now(UTC),
    )


def _run_source_coverage_sweep(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    run_id: str,
    step_id: str,
    step: dict[str, Any],
    dry_run: bool,
) -> dict[str, Any]:
    max_batches = int(step.get("max_batches", 10))
    if max_batches <= 0:
        raise ValueError("source_dispatch.coverage_sweep max_batches must be positive")
    source_types = tuple(str(item) for item in step.get("source_types") or ())
    source_ids = tuple(str(item) for item in step.get("source_ids") or ())
    budget = DispatchBudget(
        max_sources=int(step.get("max_sources", 24)),
        max_requests=int(step.get("max_requests", 80)),
        max_wall_seconds=int(step.get("max_wall_seconds", 300)),
        max_per_host=int(step.get("max_per_host", 2)),
        max_bytes=int(step.get("max_bytes", 64 * 1024 * 1024)),
        lease_seconds=int(step.get("lease_seconds", 900)),
    )
    dispatcher = AdaptiveSourceDispatcher(conn)
    aggregate_counts = {field: 0 for field in _SOURCE_COVERAGE_COUNT_FIELDS}
    collected_source_ids: list[str] = []
    collected_source_types: set[str] = set()
    source_results: list[dict[str, Any]] = []
    batch_results: list[dict[str, Any]] = []
    claim_count = 0
    stopped_reason = "max_batches_reached"

    for batch_number in range(1, max_batches + 1):
        batch = dispatcher.claim_due(
            run_id=run_id,
            step_id=f"{step_id}.batch_{batch_number:02d}",
            now=datetime.now(UTC),
            source_types=source_types,
            source_ids=source_ids,
            budget=budget,
        )
        claim_count += 1
        dispatch_result = batch.as_result()
        claimed_ids = tuple(str(item) for item in dispatch_result.get("source_ids") or ())
        if not claimed_ids:
            stopped_reason = "no_due_sources"
            break

        collect_started = time.monotonic()
        collection_result = collect_source_coverage(
            conn,
            artifact_dir=artifact_dir,
            source_types=(),
            source_ids=claimed_ids,
            limit_per_source=int(step.get("limit_per_source", 3)),
            dry_run=dry_run,
            run_id=run_id,
        )
        _record_collector_results(conn, run_id, collection_result)
        completion_result = _complete_source_coverage_dispatch(
            conn,
            dispatch_result=dispatch_result,
            collection_result=collection_result,
            collect_started=collect_started,
        )
        collection_result["source_dispatch"] = completion_result
        collected_source_ids.extend(claimed_ids)
        collected_source_types.update(item.source_type for item in batch.items)
        source_results.extend(
            item
            for item in collection_result.get("sources", [])
            if isinstance(item, dict)
        )
        for field in _SOURCE_COVERAGE_COUNT_FIELDS:
            aggregate_counts[field] += int(collection_result.get(field) or 0)
        batch_results.append(
            {
                "batch_number": batch_number,
                "batch_id": dispatch_result.get("batch_id"),
                "source_count": len(claimed_ids),
                "source_ids": list(claimed_ids),
                "collection_status": collection_result.get("status"),
                "health_status": collection_result.get("health_status"),
                "event_count": int(collection_result.get("event_count") or 0),
                "new_document_count": int(collection_result.get("new_document_count") or 0),
                "updated_document_count": int(collection_result.get("updated_document_count") or 0),
                "failed_source_count": int(collection_result.get("failed_source_count") or 0),
                "source_dispatch": completion_result,
            }
        )

    if not collected_source_ids:
        status = "no_due_sources"
        health_status = "no_due_sources"
    elif aggregate_counts["failed_source_count"]:
        status = "partial"
        health_status = "degraded_partial"
    elif aggregate_counts["new_document_count"]:
        status = "pass"
        health_status = "healthy_new"
    elif aggregate_counts["updated_document_count"]:
        status = "pass"
        health_status = "healthy_updated"
    else:
        status = "pass"
        health_status = "healthy_unchanged"

    result = {
        "status": status,
        "health_status": health_status,
        "collector": "source_coverage_sweep",
        "run_id": run_id,
        "dry_run": dry_run,
        "source_types": list(source_types),
        "source_ids": collected_source_ids,
        "source_count": len(collected_source_ids),
        "source_type_count": len(collected_source_types),
        "batch_count": len(batch_results),
        "claim_count": claim_count,
        "max_batches": max_batches,
        "stopped_reason": stopped_reason,
        "batches": batch_results,
        "sources": source_results,
        **aggregate_counts,
    }
    write_json(artifact_dir / "source-coverage.json", result)
    return result


def _private_sources_disabled_result(step: dict[str, Any], runtime_profile_name: str) -> dict[str, Any]:
    return {
        "status": "skipped_runtime_profile",
        "reason": "private_browser_sources_disabled",
        "runtime_profile": runtime_profile_name,
        "collector": step.get("type", "private_sources"),
        "source_ids": list(step.get("source_ids") or []),
        "event_count": 0,
    }


def _step_runtime_gate_result(step: dict[str, Any], runtime_profile) -> dict[str, Any] | None:
    profile_name = str(runtime_profile.name)
    allowed_profiles = [str(item) for item in step.get("allowed_profiles") or [] if item]
    forbidden_profiles = [str(item) for item in step.get("forbidden_profiles") or [] if item]
    if allowed_profiles and profile_name not in allowed_profiles:
        return {
            "status": "skipped_runtime_profile",
            "reason": "profile_not_allowed",
            "runtime_profile": profile_name,
            "allowed_profiles": allowed_profiles,
        }
    if forbidden_profiles and profile_name in forbidden_profiles:
        return {
            "status": "skipped_runtime_profile",
            "reason": "profile_forbidden",
            "runtime_profile": profile_name,
            "forbidden_profiles": forbidden_profiles,
        }
    required = [str(item) for item in step.get("requires_capabilities") or [] if item]
    if step.get("requires_capability"):
        required.append(str(step["requires_capability"]))
    if step.get("private_runtime_required"):
        required.append("private_browser_sources")
    missing = sorted(
        {
            capability
            for capability in required
            if not runtime_profile.capabilities.get(capability, False)
        }
    )
    if missing:
        return {
            "status": "skipped_runtime_profile",
            "reason": "missing_runtime_capability",
            "runtime_profile": profile_name,
            "missing_capabilities": missing,
        }
    return None


def _effective_ai_mode(step: dict[str, Any], *, dry_run: bool) -> str | None:
    """Resolve the AI mode a contract step should use in this run.

    Contract dry-runs are used for deployment, migration, and scheduler checks.
    They must exercise deterministic control flow without requiring live
    Vertex/CPA/Codex credentials. Real runs keep the configured mode.
    """

    ai_mode = step.get("ai_mode")
    if dry_run and ai_mode and not bool(step.get("allow_ai_in_dry_run", False)):
        return "off"
    return ai_mode


def _latest_analysis_topic_ids(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    analysis_phase: str | None = None,
) -> tuple[str, ...]:
    phase_filter = ""
    params: list[str] = [run_id]
    if analysis_phase:
        phase_filter = " AND json_extract(raw_json, '$.analysis_phase') = ?"
        params.append(analysis_phase)
    row = conn.execute(
        f"""
        SELECT selected_topics_json
        FROM analysis_runs
        WHERE run_id=?
          AND contract_id='daily-heavy-intelligence'
          AND status='completed'
          {phase_filter}
        ORDER BY started_at DESC, id DESC
        LIMIT 1
        """,
        tuple(params),
    ).fetchone()
    if row is None:
        return ()
    raw = row["selected_topics_json"] if isinstance(row, sqlite3.Row) else row[0]
    try:
        values = json.loads(str(raw or "[]"))
    except (TypeError, ValueError):
        return ()
    if not isinstance(values, list):
        return ()
    return tuple(
        dict.fromkeys(str(value).strip() for value in values if str(value).strip())
    )


def _required_analysis_topic_ids(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    step_id: str,
    analysis_phase: str | None = None,
    analysis_run_id: str | None = None,
    accepted_statuses: tuple[str, ...] = ("completed",),
) -> tuple[str, ...]:
    if analysis_run_id:
        status_placeholders = ", ".join("?" for _ in accepted_statuses)
        row = conn.execute(
            f"""
            SELECT selected_topics_json
            FROM analysis_runs
            WHERE id=? AND run_id=?
              AND contract_id='daily-heavy-intelligence'
              AND status IN ({status_placeholders})
            """,
            (analysis_run_id, run_id, *accepted_statuses),
        ).fetchone()
        if row is None:
            raise RuntimeError(
                f"invalid_analysis_run_scope:{step_id}: analysis run "
                f"{analysis_run_id} is not an accepted daily-heavy run for {run_id}"
            )
        raw = row["selected_topics_json"] if isinstance(row, sqlite3.Row) else row[0]
        try:
            values = json.loads(str(raw or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            values = []
        topic_ids = tuple(
            dict.fromkeys(
                str(value).strip()
                for value in values if str(value).strip()
            )
        ) if isinstance(values, list) else ()
    else:
        topic_ids = _latest_analysis_topic_ids(
            conn,
            run_id=run_id,
            analysis_phase=analysis_phase,
        )
    if not topic_ids:
        raise RuntimeError(
            f"missing_analysis_topic_scope:{step_id}: run {run_id} has no selected analysis topics"
        )
    return topic_ids


def _accepted_analysis_run_statuses(step: dict[str, Any]) -> tuple[str, ...]:
    configured = step.get("accepted_analysis_run_statuses")
    if configured is None:
        return ("completed",)
    if not isinstance(configured, list):
        raise RuntimeError("accepted_analysis_run_statuses must be a list")
    statuses = tuple(
        dict.fromkeys(str(value).strip() for value in configured if str(value).strip())
    )
    allowed = {"completed", "partial_quality_failure"}
    unsupported = sorted(set(statuses) - allowed)
    if not statuses or unsupported:
        detail = ",".join(unsupported) if unsupported else "empty"
        raise RuntimeError(f"invalid_accepted_analysis_run_statuses:{detail}")
    return statuses


def _required_analysis_run_id_from_step(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    step_id: str,
    source_step_id: str,
    step_results_by_id: dict[str, dict[str, Any]],
    accepted_statuses: tuple[str, ...] = ("completed",),
) -> str:
    source_result = step_results_by_id.get(source_step_id)
    if source_result is None:
        raise RuntimeError(
            f"missing_analysis_source_step:{step_id}: step {source_step_id} has no result"
        )
    analysis_run_id = str(source_result.get("analysis_run_id") or "").strip()
    if not analysis_run_id:
        raise RuntimeError(
            f"missing_analysis_run_scope:{step_id}: step {source_step_id} produced no analysis run"
        )
    status_placeholders = ", ".join("?" for _ in accepted_statuses)
    row = conn.execute(
        f"""
        SELECT 1 FROM analysis_runs
        WHERE id=? AND run_id=?
          AND contract_id='daily-heavy-intelligence'
          AND status IN ({status_placeholders})
        """,
        (analysis_run_id, run_id, *accepted_statuses),
    ).fetchone()
    if row is None:
        raise RuntimeError(
            f"invalid_analysis_run_scope:{step_id}: step {source_step_id} produced "
            f"analysis run {analysis_run_id} outside accepted statuses "
            f"{list(accepted_statuses)}"
        )
    return analysis_run_id


def _analysis_run_id_for_step(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    step_id: str,
    step: dict[str, Any],
    step_results_by_id: dict[str, dict[str, Any]],
    required: bool = False,
) -> str | None:
    analysis_run_id = str(step.get("analysis_run_id") or "").strip() or None
    source_step_id = str(step.get("analysis_run_id_from_step") or "").strip()
    if analysis_run_id is None and source_step_id:
        analysis_run_id = _required_analysis_run_id_from_step(
            conn,
            run_id=run_id,
            step_id=step_id,
            source_step_id=source_step_id,
            step_results_by_id=step_results_by_id,
            accepted_statuses=_accepted_analysis_run_statuses(step),
        )
    if analysis_run_id is None and (
        bool(step.get("analysis_run_id_from_latest", False))
        or bool(step.get("topic_ids_from_analysis_run", False))
    ):
        analysis_run_id = _required_latest_analysis_run_id(
            conn,
            run_id=run_id,
            step_id=step_id,
            analysis_phase=str(step.get("analysis_phase") or "").strip() or None,
        )
    if required and analysis_run_id is None:
        raise RuntimeError(f"missing_analysis_run_scope:{step_id}")
    return analysis_run_id


def _required_latest_analysis_run_id(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    step_id: str,
    analysis_phase: str | None = None,
) -> str:
    analysis_run_id = latest_analysis_run_id(
        conn,
        run_id=run_id,
        analysis_phase=analysis_phase,
    )
    if not analysis_run_id:
        phase_detail = f" phase {analysis_phase}" if analysis_phase else ""
        raise RuntimeError(
            f"missing_analysis_run_scope:{step_id}: run {run_id} has no{phase_detail} analysis run"
        )
    return analysis_run_id


def _required_dossier_ids_from_step(
    *,
    step: dict[str, Any],
    step_id: str,
    step_results_by_id: dict[str, dict[str, Any]],
) -> tuple[str, ...]:
    source_step_id = str(step.get("dossier_ids_from_step") or "").strip()
    if not source_step_id:
        return ()
    source_result = step_results_by_id.get(source_step_id)
    if source_result is None:
        raise RuntimeError(
            f"missing_dossier_source_step:{step_id}: step {source_step_id} has no result"
        )
    dossier_ids = tuple(
        dict.fromkeys(
            str(item).strip()
            for item in source_result.get("dossier_ids") or []
            if str(item).strip()
        )
    )
    if not dossier_ids:
        raise RuntimeError(
            f"missing_dossier_scope:{step_id}: step {source_step_id} produced no dossiers"
        )
    return dossier_ids


def _required_dossier_topic_mapping_from_step(
    *,
    step: dict[str, Any],
    step_id: str,
    step_results_by_id: dict[str, dict[str, Any]],
) -> tuple[tuple[str, str], ...]:
    source_step_id = str(
        step.get("dossier_topic_mapping_from_step") or ""
    ).strip()
    if not source_step_id:
        return ()
    source_result = step_results_by_id.get(source_step_id)
    if source_result is None:
        raise RuntimeError(
            f"missing_dossier_mapping_source_step:{step_id}: "
            f"step {source_step_id} has no result"
        )
    mapping = tuple(
        (
            str(item.get("dossier_id") or "").strip(),
            str(item.get("topic_id") or "").strip(),
        )
        for item in source_result.get("topic_results") or []
        if isinstance(item, dict)
        and str(item.get("dossier_id") or "").strip()
        and str(item.get("topic_id") or "").strip()
    )
    dossier_ids = _required_dossier_ids_from_step(
        step={"dossier_ids_from_step": source_step_id},
        step_id=step_id,
        step_results_by_id=step_results_by_id,
    )
    if (
        not mapping
        or tuple(dossier_id for dossier_id, _topic_id in mapping) != dossier_ids
        or len({dossier_id for dossier_id, _topic_id in mapping}) != len(mapping)
    ):
        raise RuntimeError(
            f"invalid_dossier_topic_mapping:{step_id}: "
            f"step {source_step_id} did not produce one ordered topic mapping "
            "for every dossier"
        )
    return mapping


def _has_resumable_capsule_state(capsule: Path, *, run_id: str) -> bool:
    if not capsule.is_file():
        return False
    try:
        with sqlite3.connect(f"file:{capsule}?mode=ro", uri=True) as conn:
            table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'"
            ).fetchone()
            if table is None:
                return False
            row = conn.execute(
                "SELECT status FROM runs WHERE id=?",
                (run_id,),
            ).fetchone()
    except sqlite3.Error:
        return False
    if row is None:
        return False
    return str(row[0] or "") != "failed_preflight"


def run_contract(
    contract_path: str | Path,
    *,
    project_root: str | Path = ".",
    dry_run: bool = False,
    run_id: str | None = None,
    runtime_context: RuntimeContext | None = None,
    resume_from_step: int = 0,
) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    context = runtime_context or RuntimeContext.from_environment(root)
    runtime_profile = context.profile
    contract_file = Path(contract_path).expanduser().resolve()
    contract = load_data(contract_file)
    if resume_from_step < 0:
        raise ValueError("resume_from_step must be non-negative")
    steps = list(contract.get("steps", []))
    if resume_from_step > len(steps):
        raise ValueError(
            f"resume_from_step {resume_from_step} exceeds contract step count {len(steps)}"
        )
    rid = run_id or new_run_id(contract.get("id", "run"))
    artifact_dir = run_dir(rid, context.artifact_root)
    trace_path = artifact_dir / "trace.jsonl"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    append_jsonl(trace_path, {"event": "run.started", "run_id": rid, "contract": contract.get("id"), "at": utc_now()})
    append_jsonl(
        trace_path,
        {
            "event": "runtime.context",
            "environment": context.environment,
            "profile": runtime_profile.name,
            "dataRoot": str(context.data_root),
            "artifactRoot": str(context.artifact_root),
            "reportRoot": str(context.report_root),
            "runtimeStateDb": str(context.runtime_state_db),
            "databaseConfigured": bool(context.database_url),
            "at": utc_now(),
        },
    )

    capsule = artifact_dir / "run.sqlite"
    reuse_existing_capsule = _has_resumable_capsule_state(capsule, run_id=rid)
    init_sqlite(capsule)
    try:
        preflight_env = {
            **os.environ,
            **runtime_profile.safe_env(),
        }
        checks = run_preflight(
            contract,
            project_root=root,
            artifact_root=context.artifact_root,
            dry_run=dry_run,
            env=preflight_env,
        )
    except PreflightError as exc:
        append_jsonl(
            trace_path,
            {"event": "preflight.failed", "error": str(exc), "at": utc_now()},
        )
        with sqlite3.connect(capsule) as failed_conn:
            sync_sources(failed_conn, root / "config/sources-registry.yaml")
            sync_people(failed_conn, root / "config/people-registry.yaml")
            _record_run(
                failed_conn,
                rid,
                contract.get("id", "unknown"),
                "running",
                artifact_dir,
            )
            _finish_run(failed_conn, rid, "failed_preflight")
        return {
            "run_id": rid,
            "status": "failed_preflight",
            "artifact_dir": str(artifact_dir),
        }
    append_jsonl(
        trace_path,
        {"event": "preflight.passed", "checks": checks, "at": utc_now()},
    )
    runtime_state_db = context.runtime_state_db
    runtime_state_projection = _runtime_state_import_projection(contract)
    if context.database_url and not dry_run:
        database_env = {
            **runtime_profile.safe_env(),
            "GETINFO_DATABASE_URL": context.database_url,
        }
        db_init = init_runtime_database(
            runtime_profile.name,
            env=database_env,
            repo_root=root,
            dry_run=False,
        )
        append_jsonl(trace_path, {"event": "postgres.schema_initialized", "result": db_init, "at": utc_now()})
        if db_init.get("status") != "passed":
            append_jsonl(
                trace_path,
                {
                    "event": "postgres.schema_initialization_failed",
                    "result": db_init,
                    "at": utc_now(),
                },
            )
            return _finish_bootstrap_failure(
                capsule=capsule,
                root=root,
                run_id=rid,
                contract_id=str(contract.get("id") or "unknown"),
                status="failed_postgres_initialization",
                artifact_dir=artifact_dir,
                trace_path=trace_path,
            )
        if reuse_existing_capsule:
            append_jsonl(
                trace_path,
                {
                    "event": "postgres.state_hydration_skipped",
                    "reason": "existing_run_capsule",
                    "at": utc_now(),
                },
            )
        else:
            hydration_target = runtime_state_db or capsule
            hydration = ensure_sqlite_cache_from_postgres(
                sqlite_path=hydration_target,
                database_url=context.database_url,
                force=os.environ.get(
                    "GETINFO_FORCE_POSTGRES_HYDRATION", ""
                ).strip().lower()
                in {"1", "true", "yes", "on"},
            )
            append_jsonl(
                trace_path,
                {
                    "event": "postgres.state_cache_ensured",
                    "result": hydration,
                    "at": utc_now(),
                },
            )
            if hydration.get("status") != "pass":
                append_jsonl(
                    trace_path,
                    {
                        "event": "postgres.state_hydration_failed",
                        "result": hydration,
                        "at": utc_now(),
                    },
                )
                return _finish_bootstrap_failure(
                    capsule=capsule,
                    root=root,
                    run_id=rid,
                    contract_id=str(contract.get("id") or "unknown"),
                    status="failed_postgres_hydration",
                    artifact_dir=artifact_dir,
                    trace_path=trace_path,
                )
    if runtime_state_db is not None:
        if dry_run and context.environment in {"test", "capsule"}:
            runtime_state_db.parent.mkdir(parents=True, exist_ok=True)
            init_sqlite(runtime_state_db)
            append_jsonl(
                trace_path,
                {
                    "event": "runtime_state.initialized",
                    "reason": "isolated_dry_run",
                    "runtime_state_db": str(runtime_state_db),
                    "at": utc_now(),
                },
            )
        if dry_run:
            append_jsonl(
                trace_path,
                {
                    "event": "runtime_state.import_skipped",
                    "reason": "dry_run",
                    "runtime_state_db": str(runtime_state_db),
                    "capsule_db": str(capsule),
                    "at": utc_now(),
                },
            )
        elif reuse_existing_capsule:
            append_jsonl(
                trace_path,
                {
                    "event": "runtime_state.import_skipped",
                    "reason": "existing_run_capsule",
                    "runtime_state_db": str(runtime_state_db),
                    "capsule_db": str(capsule),
                    "at": utc_now(),
                },
            )
        else:
            state_import = import_runtime_state_to_capsule(
                runtime_state_db=runtime_state_db,
                capsule_db=capsule,
                projection=runtime_state_projection,
            )
            append_jsonl(
                trace_path,
                {"event": "runtime_state.imported", "result": state_import, "at": utc_now()},
            )
    conn = sqlite3.connect(capsule)
    try:
        sync_sources(conn, root / "config/sources-registry.yaml")
        sync_people(conn, root / "config/people-registry.yaml")
        _record_run(conn, rid, contract.get("id", "unknown"), "running", artifact_dir)

        status = "passed"
        dossier_ids_by_topic: dict[str, str] = {}
        step_results_by_id: dict[str, dict[str, Any]] = {}
        contract_id = str(contract.get("id") or "unknown")
        execution_sha256 = _execution_fingerprint(
            root=root,
            contract_path=contract_file,
            contract=contract,
        )
        append_jsonl(
            trace_path,
            {
                "event": "run.execution_fingerprint",
                "sha256": execution_sha256,
                "receipt_schema_version": _STEP_RECEIPT_VERSION,
                "at": utc_now(),
            },
        )
        for step_index, step in enumerate(steps):
            step_type = step.get("type")
            step_id = str(step.get("id") or step_type or f"step-{step_index}")
            input_sha256 = _step_input_fingerprint(
                execution_sha256=execution_sha256,
                contract_id=contract_id,
                step=step,
                step_index=step_index,
                dry_run=dry_run,
                runtime_profile=runtime_profile,
            )
            if step_index < resume_from_step:
                resumed_result, invalid_reason, receipt = _load_valid_step_receipt(
                    artifact_dir=artifact_dir,
                    contract_id=contract_id,
                    step=step,
                    step_index=step_index,
                    step_id=step_id,
                    input_sha256=input_sha256,
                    ignore_input_sha256=True,
                )
                verification_source = "receipt"
                if resumed_result is None and receipt is None:
                    resumed_result, invalid_reason = _load_trace_verified_step_result(
                        artifact_dir=artifact_dir,
                        step_index=step_index,
                        step_id=step_id,
                    )
                    verification_source = "trace_result_sha256"
                    if resumed_result is not None and not _trace_result_allows_explicit_resume(
                        resumed_result,
                        step,
                    ):
                        resumed_result = None
                        invalid_reason = "trace_result_not_resumable"
                elif resumed_result is not None and not _trace_result_allows_explicit_resume(
                    resumed_result,
                    step,
                ):
                    resumed_result = None
                    invalid_reason = "receipt_result_not_resumable_under_current_contract"
                if resumed_result is None:
                    status = "failed_resume_checkpoint"
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.resume_checkpoint_invalid",
                            "step_id": step_id,
                            "step_index": step_index,
                            "reason": invalid_reason or "receipt_missing",
                            "at": utc_now(),
                        },
                    )
                    break
                if step_type == "dossier.sync_topic":
                    topic_id = str(resumed_result.get("topic_id") or step.get("topic_id") or "")
                    dossier_id = str(resumed_result.get("dossier_id") or "")
                    if topic_id and dossier_id:
                        dossier_ids_by_topic[topic_id] = dossier_id
                step_results_by_id[step_id] = resumed_result
                append_jsonl(
                    trace_path,
                    {
                        "event": "step.resumed_explicit",
                        "step_id": step_id,
                        "step_index": step_index,
                        "input_sha256": input_sha256,
                        "receipt_input_sha256": receipt.get("input_sha256") if receipt else None,
                        "result_artifact": receipt.get("result_artifact") if receipt else None,
                        "verification_source": verification_source,
                        "at": utc_now(),
                    },
                )
                continue
            resumed_result, invalid_reason, receipt = _load_valid_step_receipt(
                artifact_dir=artifact_dir,
                contract_id=contract_id,
                step=step,
                step_index=step_index,
                step_id=step_id,
                input_sha256=input_sha256,
            )
            if resumed_result is not None:
                if step_type == "dossier.sync_topic":
                    topic_id = str(resumed_result.get("topic_id") or step.get("topic_id") or "")
                    dossier_id = str(resumed_result.get("dossier_id") or "")
                    if topic_id and dossier_id:
                        dossier_ids_by_topic[topic_id] = dossier_id
                step_results_by_id[step_id] = resumed_result
                append_jsonl(
                    trace_path,
                    {
                        "event": "step.resumed",
                        "step_id": step_id,
                        "step_index": step_index,
                        "input_sha256": input_sha256,
                        "result_artifact": receipt.get("result_artifact") if receipt else None,
                        "at": utc_now(),
                    },
                )
                continue
            if invalid_reason:
                append_jsonl(
                    trace_path,
                    {
                        "event": "step.receipt_invalidated",
                        "step_id": step_id,
                        "step_index": step_index,
                        "reason": invalid_reason,
                        "at": utc_now(),
                    },
                )
            append_jsonl(
                trace_path,
                {
                    "event": "step.started",
                    "step": step,
                    "step_index": step_index,
                    "input_sha256": input_sha256,
                    "at": utc_now(),
                },
            )
            gated_result = _step_runtime_gate_result(step, runtime_profile)
            if gated_result is not None:
                step_results_by_id[step_id] = gated_result
                completion = _append_step_completed(
                    trace_path=trace_path,
                    artifact_dir=artifact_dir,
                    step_id=step_id,
                    result=gated_result,
                    step_index=step_index,
                )
                _write_step_receipt(
                    artifact_dir=artifact_dir,
                    contract_id=contract_id,
                    step=step,
                    step_index=step_index,
                    step_id=step_id,
                    input_sha256=input_sha256,
                    completion=completion,
                )
                continue
            try:
                if step_type == "collector.noop":
                    source_id = step.get("source_id", step.get("source_type", "unknown_source"))
                    _update_source_health(conn, source_id, rid, True)
                    result = {"status": "pass", "dry_run": dry_run}
                elif step_type == "collector.manual_clipper":
                    env_paths, env_roots = paths_from_environment(
                        paths_env=str(
                            step.get("paths_env")
                            or "GETINFO_MANUAL_CAPTURE_PATHS_JSON"
                        ),
                        root_env=str(
                            step.get("root_env") or "GETINFO_STUDYOS_DROPZONE"
                        ),
                    )
                    configured_paths = [
                        Path(str(item)).expanduser()
                        for item in step.get("paths") or ()
                    ]
                    configured_roots = [
                        Path(str(item)).expanduser()
                        for item in step.get("roots") or ()
                    ]
                    object_root = Path(
                        os.environ.get(
                            "GETINFO_SOURCE_OBJECT_ROOT",
                            str(root / "data" / "source-objects"),
                        )
                    ).expanduser()
                    result = ingest_manual_clipper_notes(
                        conn,
                        artifact_dir=artifact_dir,
                        paths=[*configured_paths, *env_paths],
                        roots=[*configured_roots, *env_roots],
                        include_globs=tuple(
                            str(item)
                            for item in step.get("include_globs") or ("**/*.md",)
                        ),
                        require_explicit_selection=bool(
                            step.get("require_explicit_selection", True)
                        ),
                        topic_ids=tuple(
                            str(item)
                            for item in step.get("topic_ids") or ()
                            if str(item).strip()
                        ),
                        research_priority=(
                            float(step["research_priority"])
                            if step.get("research_priority") is not None
                            else None
                        ),
                        object_root=object_root,
                        run_id=rid,
                        dry_run=dry_run,
                    )
                elif step_type == "collector.official_plan":
                    result = collect_official_plan_events(
                        conn,
                        artifact_dir=artifact_dir,
                        plan_path=root / step.get("plan_path", "config/deep-research-official-plan.yaml"),
                        dry_run=dry_run,
                    )
                elif step_type == "collector.x_sources":
                    source_types = tuple(step.get("source_types") or ([step["source_type"]] if step.get("source_type") else ["personal_x", "x_official"]))
                    source_ids = tuple(str(item) for item in step.get("source_ids") or ())
                    result = collect_x_sources(
                        conn,
                        artifact_dir=artifact_dir,
                        source_types=source_types,
                        source_ids=source_ids,
                        limit_per_source=int(step.get("limit_per_source", 5)),
                        dry_run=dry_run,
                    )
                    _record_collector_results(conn, rid, result)
                elif step_type == "collector.papers":
                    source_types = tuple(step.get("source_types") or ([step["source_type"]] if step.get("source_type") else ["paper_index"]))
                    source_ids = tuple(str(item) for item in step.get("source_ids") or ())
                    result = collect_paper_sources(
                        conn,
                        artifact_dir=artifact_dir,
                        source_types=source_types,
                        source_ids=source_ids,
                        default_max_results=int(step.get("max_results", 5)),
                        dry_run=dry_run,
                    )
                    _record_collector_results(conn, rid, result)
                elif step_type == "collector.personal_feeds":
                    source_ids = tuple(step.get("source_ids") or ())
                    requires_private = bool(step.get("requires_private_sources", True))
                    if requires_private and not runtime_profile.capabilities.get("private_browser_sources", False):
                        result = _private_sources_disabled_result(step, runtime_profile.name)
                    else:
                        result = collect_personal_feed_sources(
                            conn,
                            artifact_dir=artifact_dir,
                            external_db_path=root / step.get("db_path", "artifacts/personal-feeds/personal-feeds.sqlite"),
                            source_ids=source_ids or None,
                            min_value_score=int(step.get("min_value_score", 25)),
                            min_text_length=int(step.get("min_text_length", 800)),
                            limit=int(step.get("limit", 50)),
                            dry_run=dry_run,
                        )
                        _record_collector_results(conn, rid, result)
                elif step_type == "collector.private_browser_feeds":
                    if not runtime_profile.capabilities.get("private_browser_sources", False):
                        result = _private_sources_disabled_result(step, runtime_profile.name)
                    else:
                        source_configs = step.get("sources") if isinstance(step.get("sources"), list) else []
                        result = collect_private_browser_feeds(
                            conn,
                            artifact_dir=artifact_dir,
                            external_db_path=root / step.get("db_path", "artifacts/personal-feeds/personal-feeds.sqlite"),
                            repo_root=root,
                            sources=[item for item in source_configs if isinstance(item, dict)],
                            profile_root=runtime_profile.paths["browser_profiles"],
                            default_headless=bool(step.get("headless", True)),
                            dry_run=dry_run,
                        )
                        _record_collector_results(conn, rid, result)
                elif step_type == "collector.people_graph":
                    result = collect_people_graph(
                        conn,
                        artifact_dir=artifact_dir,
                        dry_run=dry_run,
                    )
                elif step_type == "collector.market_data":
                    result = collect_market_data(
                        conn,
                        artifact_dir=artifact_dir,
                        config_path=root / step.get("config_path", "config/market-symbols.yaml"),
                        dry_run=dry_run,
                    )
                    if not dry_run:
                        _update_source_health(conn, "src_market_yahoo", rid, result.get("status") == "pass")
                elif step_type == "source_dispatch.claim_due":
                    dispatcher = AdaptiveSourceDispatcher(conn)
                    batch = dispatcher.claim_due(
                        run_id=rid,
                        step_id=step_id,
                        now=datetime.now(UTC),
                        source_types=tuple(str(item) for item in step.get("source_types") or ()),
                        source_ids=tuple(str(item) for item in step.get("source_ids") or ()),
                        budget=DispatchBudget(
                            max_sources=int(step.get("max_sources", 24)),
                            max_requests=int(step.get("max_requests", 80)),
                            max_wall_seconds=int(step.get("max_wall_seconds", 300)),
                            max_per_host=int(step.get("max_per_host", 2)),
                            max_bytes=int(step.get("max_bytes", 64 * 1024 * 1024)),
                            lease_seconds=int(step.get("lease_seconds", 900)),
                        ),
                    )
                    result = batch.as_result()
                elif step_type == "source_dispatch.coverage_sweep":
                    result = _run_source_coverage_sweep(
                        conn,
                        artifact_dir=artifact_dir,
                        run_id=rid,
                        step_id=step_id,
                        step=step,
                        dry_run=dry_run,
                    )
                elif step_type == "collector.source_coverage":
                    dispatch_from = str(step.get("dispatch_from") or "").strip()
                    dispatch_result = (
                        step_results_by_id.get(dispatch_from)
                        if dispatch_from
                        else None
                    )
                    if dispatch_from and dispatch_result is None:
                        raise ValueError(
                            f"collector.source_coverage dispatch_from step is unavailable: {dispatch_from}"
                        )
                    source_types = tuple(step.get("source_types") or ())
                    source_ids = tuple(str(item) for item in step.get("source_ids") or ())
                    if dispatch_result is not None:
                        source_ids = tuple(
                            str(item)
                            for item in dispatch_result.get("source_ids") or ()
                            if str(item)
                        )
                        source_types = ()
                    if dispatch_result is not None and not source_ids:
                        result = {
                            "status": "no_due_sources",
                            "collector": "source_coverage",
                            "run_id": rid,
                            "dispatch_from": dispatch_from,
                            "dispatch_batch_id": dispatch_result.get("batch_id"),
                            "source_count": 0,
                            "event_count": 0,
                            "sources": [],
                        }
                    else:
                        effective_source_types = source_types
                        if not effective_source_types and not source_ids:
                            effective_source_types = (
                                "personal_blog",
                                "community_search",
                                "community_forum",
                                "developer_qna",
                                "github_discussions",
                                "developer_events",
                                "developer_platform",
                                "university_lab_news",
                                "official_blog",
                            )
                        collect_started = time.monotonic()
                        result = collect_source_coverage(
                            conn,
                            artifact_dir=artifact_dir,
                            source_types=effective_source_types,
                            source_ids=source_ids,
                            limit_per_source=int(step.get("limit_per_source", 3)),
                            dry_run=dry_run,
                            run_id=rid,
                        )
                        _record_collector_results(conn, rid, result)
                        if dispatch_result is not None:
                            completion_result = _complete_source_coverage_dispatch(
                                conn,
                                dispatch_result=dispatch_result,
                                collection_result=result,
                                collect_started=collect_started,
                            )
                            result["source_dispatch"] = completion_result
                elif step_type == "source_universe.plan":
                    result = plan_source_universe_coverage(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        config_path=root / step.get("config_path", "config/source-universe.yaml"),
                        limit_per_family=int(step.get("limit_per_family", 3)),
                        domain_ids=tuple(str(item) for item in step.get("domain_ids") or ()),
                        family_ids=tuple(str(item) for item in step.get("family_ids") or ()),
                        dry_run=dry_run,
                    )
                elif step_type == "source_registry.promotion_smoke":
                    result = run_source_registry_promotion_smoke(
                        repo_root=root,
                        profile_name=runtime_profile.name,
                        proposal_path=step.get("proposal_path"),
                        run_id=rid,
                        timestamp=utc_now(),
                        limit=int(step.get("limit", 5)),
                        execute=bool(step.get("execute", False)) and not dry_run,
                        min_sources=int(step.get("min_sources", 1)),
                    )
                elif step_type == "source_registry.promotion_apply":
                    result = apply_source_registry_promotion(
                        repo_root=root,
                        profile_name=runtime_profile.name,
                        proposal_path=step.get("proposal_path"),
                        registry_path=step.get("registry_path"),
                        approval_note=str(step.get("approval_note") or ""),
                        execute=bool(step.get("execute", False)) and not dry_run,
                        limit=int(step["limit"]) if step.get("limit") is not None else None,
                        timestamp=utc_now(),
                    )
                elif step_type == "expert_corpus.activate":
                    result = run_expert_corpus_activation(
                        repo_root=root,
                        profile_name=runtime_profile.name,
                        connection=conn,
                        lens_ids=[str(item) for item in step.get("lens_ids", [])]
                        if step.get("lens_ids") is not None
                        else None,
                        timestamp=utc_now(),
                        run_id=rid,
                    )
                elif step_type == "expert_corpus.audit":
                    result = run_expert_corpus_audit(
                        repo_root=root,
                        connection=conn,
                        lens_ids=[str(item) for item in step.get("lens_ids", [])]
                        if step.get("lens_ids") is not None
                        else None,
                        artifact_dir=artifact_dir / str(step.get("artifact_slug") or "expert-corpus"),
                        timestamp=utc_now(),
                        run_id=rid,
                    )
                elif step_type == "expert_corpus.hydrate_registered":
                    result = hydrate_registered_expert_corpus(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir
                        / str(step.get("artifact_slug") or "expert-corpus-hydration"),
                        origin_run_id=(
                            rid if step.get("current_run_only") else step.get("origin_run_id")
                        ),
                        lens_ids=tuple(str(item) for item in step.get("lens_ids", ())) or None,
                        limit=int(step.get("limit", 8)),
                    )
                elif step_type == "candidate_queue.build":
                    source_types = step.get("source_types")
                    if source_types is None and step.get("source_type"):
                        source_types = [step["source_type"]]
                    result = build_candidate_queue(
                        conn,
                        source_types=source_types,
                        source_ids=tuple(str(item) for item in step.get("source_ids", ())) or None,
                        candidate_types=tuple(
                            str(item) for item in step.get("candidate_types", ())
                        )
                        or None,
                    )
                elif step_type == "ranker.score":
                    result = score_candidates(
                        conn,
                        run_id=rid,
                        limit=step.get("limit"),
                        source_ids=tuple(
                            str(item) for item in step.get("source_ids", ())
                        )
                        or None,
                        candidate_types=tuple(
                            str(item) for item in step.get("candidate_types", ())
                        )
                        or None,
                        max_age_days=(
                            int(step["max_age_days"])
                            if step.get("max_age_days") is not None
                            else None
                        ),
                    )
                elif step_type == "topic.assign_backfill":
                    result = assign_topics_and_backfill(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        main_window_days=int(step.get("main_window_days", 30)),
                        deep_window_days=int(step.get("deep_window_days", 90)),
                        extended_window_days=int(step.get("extended_window_days", 150)),
                        max_events=int(step.get("max_events", 500)),
                        source_ids=tuple(str(item) for item in step.get("source_ids", ())) or None,
                        focus_topic_ids=tuple(
                            str(item) for item in step.get("focus_topic_ids", ())
                        ) or None,
                    )
                elif step_type == "document_grounding.ensure":
                    result = ensure_source_documents(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        max_documents=int(step.get("max_documents", 50)),
                    )
                elif step_type == "document_grounding.publication_fulltexts":
                    result = backfill_publication_fulltexts(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 5)),
                        dry_run=dry_run,
                    )
                elif step_type == "opportunity_events.expand":
                    result = expand_opportunity_events(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        profile_path=root
                        / step.get(
                            "profile_path",
                            "config/personal-opportunity-profile.yaml",
                        ),
                        ai_mode=_effective_ai_mode(step, dry_run=dry_run),
                        limit=int(step.get("limit", 20)),
                        due_only=bool(step.get("due_only", False)),
                    )
                elif step_type == "opportunity_events.quality_gate":
                    result = audit_opportunity_events(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        min_verified_events=int(step.get("min_verified_events", 0)),
                    )
                elif step_type == "research_expansion.mine":
                    expansion_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "top_clusters": int(step.get("top_clusters", 5)),
                        "ai_mode": _effective_ai_mode(step, dry_run=dry_run),
                    }
                    if "topic_ids" in step:
                        expansion_args["topic_ids"] = tuple(
                            str(item) for item in step.get("topic_ids") or [] if str(item).strip()
                        )
                    if "lane_ids" in step:
                        expansion_args["lanes"] = tuple(
                            str(item) for item in step.get("lane_ids") or [] if str(item).strip()
                        )
                    result = run_research_expansion(conn, **expansion_args)
                elif step_type == "research_invention.mine":
                    invention_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "top_clusters": int(step.get("top_clusters", 5)),
                        "ai_mode": _effective_ai_mode(step, dry_run=dry_run),
                    }
                    if "topic_ids" in step:
                        invention_args["topic_ids"] = tuple(
                            str(item) for item in step.get("topic_ids") or [] if str(item).strip()
                        )
                    elif bool(step.get("topic_ids_from_analysis_run", False)):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        invention_args["topic_ids"] = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    if "lane_ids" in step:
                        invention_args["lanes"] = tuple(
                            str(item) for item in step.get("lane_ids") or [] if str(item).strip()
                        )
                    result = run_research_invention(conn, **invention_args)
                elif step_type == "research_institute.loop":
                    result = run_research_institute_loop(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 5)),
                        min_portfolio_score=float(step.get("min_portfolio_score", 45.0)),
                    )
                elif step_type == "research_actions.execute":
                    action_topic_ids: tuple[str, ...] | None = None
                    if "topic_ids" in step:
                        action_topic_ids = tuple(
                            str(item) for item in step.get("topic_ids") or [] if str(item).strip()
                        )
                    elif bool(step.get("topic_ids_from_analysis_run", False)):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        action_topic_ids = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    action_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "topic_limit": int(step.get("topic_limit", 5)),
                        "action_limit": int(step.get("action_limit", 20)),
                        "max_rounds": int(step.get("max_rounds", 2)),
                        "ai_mode": _effective_ai_mode(step, dry_run=dry_run),
                    }
                    if action_topic_ids is not None:
                        action_args["topic_ids"] = action_topic_ids
                    result = run_research_action_loop(conn, **action_args)
                elif step_type == "research_blackboard.compile":
                    result = compile_research_blackboard(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 20)),
                    )
                elif step_type == "research_blackboard.schedule":
                    result = schedule_blackboard_exploration_tasks(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 20)),
                        limit=int(step.get("limit", 40)),
                    )
                elif step_type == "information_neurons.build":
                    result = build_information_neurons(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 20)),
                    )
                elif step_type == "exploration.normalize_queries":
                    result = normalize_exploration_task_queries_conn(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        execute=not dry_run,
                        limit=int(step.get("limit", 1000)),
                    )
                elif step_type == "exploration.schedule":
                    result = schedule_exploration_backlog(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        budget_points=int(step.get("budget_points", 12)),
                        limit=int(step.get("limit", 30)),
                        execute_private=bool(step.get("execute_private", False)),
                        generated_by=step.get("generated_by"),
                        topic_ids=tuple(str(item) for item in step.get("topic_ids", ())) or None,
                        origin_run_id=(rid if step.get("current_run_only") else step.get("origin_run_id")),
                        fair_by_topic=bool(step.get("fair_by_topic", False)),
                    )
                elif step_type == "exploration.execute":
                    max_wall_seconds = step.get("max_wall_seconds")
                    exploration_topic_ids = (
                        tuple(str(item) for item in step.get("topic_ids", ())) or None
                    )
                    if (
                        exploration_topic_ids is None
                        and bool(step.get("topic_ids_from_analysis_run", False))
                    ):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        exploration_topic_ids = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    result = run_exploration_loop(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 20)),
                        execute_private=bool(step.get("execute_private", False)),
                        max_rounds=int(step.get("max_rounds", 3)),
                        hard_max_rounds=(
                            int(step["hard_max_rounds"])
                            if step.get("hard_max_rounds") is not None
                            else None
                        ),
                        max_results_per_provider=int(step.get("max_results_per_provider", 4)),
                        ai_mode=_effective_ai_mode(step, dry_run=dry_run),
                        require_queued=bool(step.get("require_queued", False)),
                        policy_path=root / step.get("policy_path", "config/exploration-depth-policy.yaml"),
                        dry_run=dry_run,
                        generated_by=step.get("generated_by"),
                        topic_ids=exploration_topic_ids,
                        origin_run_id=(rid if step.get("current_run_only") else step.get("origin_run_id")),
                        max_wall_seconds=int(max_wall_seconds) if max_wall_seconds is not None else None,
                        artifact_slug=str(step.get("id") or "exploration"),
                    )
                elif step_type == "daily_heavy.analyze":
                    daily_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "top_clusters": int(step.get("top_clusters", 5)),
                        "ai_mode": _effective_ai_mode(step, dry_run=dry_run),
                    }
                    if "analysis_phase" in step:
                        daily_args["analysis_phase"] = str(step["analysis_phase"])
                    if "topic_ids" in step:
                        daily_args["topic_ids"] = tuple(
                            str(item) for item in step.get("topic_ids") or [] if str(item).strip()
                        )
                    elif bool(step.get("topic_ids_from_analysis_run", False)):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        daily_args["topic_ids"] = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    if "lane_ids" in step:
                        daily_args["lanes"] = tuple(
                            str(item) for item in step.get("lane_ids") or [] if str(item).strip()
                        )
                    result = run_daily_heavy_analysis(conn, **daily_args)
                elif step_type == "signal.promote_analysis_ready":
                    promotion_analysis_run_id = _analysis_run_id_for_step(
                        conn,
                        run_id=rid,
                        step_id=step_id,
                        step=step,
                        step_results_by_id=step_results_by_id,
                        required=bool(
                            step.get("analysis_run_id_from_step")
                            or step.get("analysis_run_id_from_latest")
                        ),
                    )
                    result = promote_analysis_ready_signals(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        min_score=float(step.get("min_score", 65.0)),
                        min_analysis_score=float(step.get("min_analysis_score", 0.75)),
                        limit=int(step.get("limit", 50)),
                        current_run_only=bool(step.get("current_run_only", False)),
                        analysis_run_id=promotion_analysis_run_id,
                    )
                elif step_type == "experiment.compile":
                    compiler_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "repository_root": root,
                        "limit": int(step.get("limit", 10)),
                    }
                    if "topic_ids" in step:
                        compiler_args["topic_ids"] = tuple(
                            str(item)
                            for item in step.get("topic_ids") or []
                            if str(item).strip()
                        )
                    elif bool(step.get("topic_ids_from_analysis_run", False)):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        compiler_args["topic_ids"] = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    result = prepare_strict_experiment_requests(
                        conn,
                        **compiler_args,
                    )
                elif step_type in {
                    "experiment.lifecycle",
                    "experiment.execute",
                    "experiment.decide",
                }:
                    budget_points = step.get("budget_points")
                    lifecycle_args: dict[str, Any] = {
                        "run_id": rid,
                        "artifact_dir": artifact_dir,
                        "repository_root": root,
                        "limit": int(step.get("limit", 10)),
                        "budget_points": int(budget_points) if budget_points is not None else None,
                    }
                    if "topic_ids" in step:
                        lifecycle_args["topic_ids"] = tuple(
                            str(item) for item in step.get("topic_ids") or [] if str(item).strip()
                        )
                    elif bool(step.get("topic_ids_from_analysis_run", False)):
                        analysis_run_id = _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        lifecycle_args["topic_ids"] = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    result = run_strict_experiment_lifecycles(conn, **lifecycle_args)
                elif step_type == "skill_factory.mine":
                    result = run_skill_factory_loop(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                    )
                elif step_type == "autoresearch.observe":
                    result = observe_autoresearch_metrics(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        metrics_path=root / step.get("metrics_path", "config/autoresearch-metrics.yaml"),
                    )
                elif step_type == "autoresearch.recommend":
                    result = recommend_autoresearch_tasks(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        metrics_path=root / step.get("metrics_path", "config/autoresearch-metrics.yaml"),
                        limit=int(step.get("limit", 20)),
                    )
                elif step_type == "autoresearch.propose_mutations":
                    result = propose_autoresearch_mutations(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 10)),
                    )
                elif step_type == "autoresearch.plan_patches":
                    result = plan_autoresearch_patches(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 10)),
                    )
                elif step_type == "autoresearch.bundle_patches":
                    result = bundle_autoresearch_patches(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 10)),
                    )
                elif step_type == "autoresearch.dispatch_patch_executions":
                    result = dispatch_autoresearch_patch_executions(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 10)),
                        execution_mode=str(step.get("execution_mode") or "proposal_only"),
                    )
                elif step_type == "autoresearch.preflight_patch_executions":
                    result = preflight_autoresearch_patch_executions(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        limit=int(step.get("limit", 10)),
                    )
                elif step_type == "autoresearch.prepare_candidate_patches":
                    result = prepare_autoresearch_candidate_patches(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        limit=int(step.get("limit", 10)),
                        dry_run=dry_run,
                    )
                elif step_type == "autoresearch.evaluate_candidate_patches":
                    result = evaluate_autoresearch_candidate_patches(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 10)),
                    )
                elif step_type == "autoresearch.execute_candidate_patches":
                    result = execute_autoresearch_candidate_patches(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        limit=int(step.get("limit", 10)),
                        dry_run=dry_run,
                        allow_execution=bool(step.get("allow_execution", False)),
                    )
                elif step_type == "quality.noop":
                    result = {"status": "pass", "dry_run": dry_run}
                elif step_type == "source_health.summary":
                    result = build_source_health_summary(
                        conn,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        run_id=rid,
                        report_root=context.report_root,
                    )
                elif step_type == "report.generate":
                    product_ids = tuple(step.get("product_ids") or ())
                    report_analysis_run_id = _analysis_run_id_for_step(
                        conn,
                        run_id=rid,
                        step_id=step_id,
                        step=step,
                        step_results_by_id=step_results_by_id,
                        required=bool(
                            step.get("analysis_run_id_from_step")
                            or step.get("analysis_run_id_from_latest")
                        ),
                    )
                    expected_dossier_ids = (
                        _required_dossier_ids_from_step(
                            step=step,
                            step_id=step_id,
                            step_results_by_id=step_results_by_id,
                        )
                        if step.get("dossier_ids_from_step")
                        else None
                    )
                    expected_dossier_topic_mapping = (
                        _required_dossier_topic_mapping_from_step(
                            step=step,
                            step_id=step_id,
                            step_results_by_id=step_results_by_id,
                        )
                        if step.get("dossier_topic_mapping_from_step")
                        else None
                    )
                    result = build_report_family(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        products_path=root / step.get("products_path", "config/output-products.yaml"),
                        product_ids=product_ids,
                        report_root=context.report_root,
                        analysis_run_id=report_analysis_run_id,
                        expected_dossier_ids=expected_dossier_ids,
                        expected_dossier_topic_mapping=(
                            expected_dossier_topic_mapping
                        ),
                    )
                elif step_type == "studyos.export":
                    product_ids = tuple(step.get("product_ids") or ())
                    result = export_reports_to_studyos(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        product_ids=product_ids or None,
                        draft_root=step.get("draft_root"),
                        dry_run=dry_run,
                    )
                elif step_type == "studyos.export_dossiers":
                    dossier_ids = tuple(step.get("dossier_ids") or ())
                    if not dossier_ids and step.get("dossier_ids_from_step"):
                        dossier_ids = _required_dossier_ids_from_step(
                            step=step,
                            step_id=step_id,
                            step_results_by_id=step_results_by_id,
                        )
                    result = export_dossiers_to_studyos(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        dossier_ids=dossier_ids or None,
                        draft_root=step.get("draft_root"),
                        limit=int(step.get("limit", 8)),
                        dry_run=dry_run,
                    )
                elif step_type == "zotero.export_dossier_papers":
                    dossier_ids = tuple(step.get("dossier_ids") or ())
                    if not dossier_ids and step.get("dossier_ids_from_step"):
                        dossier_ids = _required_dossier_ids_from_step(
                            step=step,
                            step_id=step_id,
                            step_results_by_id=step_results_by_id,
                        )
                    result = export_dossier_papers_to_zotero(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        dossier_ids=dossier_ids or None,
                        import_root=step.get("import_root"),
                        limit=int(step.get("limit", 8)),
                        dry_run=dry_run,
                    )
                elif step_type == "dossier.sync_active_topics":
                    dossier_analysis_run_id = _analysis_run_id_for_step(
                        conn,
                        run_id=rid,
                        step_id=step_id,
                        step=step,
                        step_results_by_id=step_results_by_id,
                        required=bool(
                            step.get("analysis_run_id_from_step")
                            or step.get("analysis_run_id_from_latest")
                        ),
                    )
                    dossier_topic_ids = (
                        tuple(
                            str(item).strip()
                            for item in step.get("topic_ids") or ()
                            if str(item).strip()
                        )
                        if "topic_ids" in step
                        else None
                    )
                    if (
                        dossier_topic_ids is None
                        and (
                            bool(step.get("topic_ids_from_analysis_run", False))
                            or dossier_analysis_run_id is not None
                        )
                    ):
                        dossier_analysis_run_id = dossier_analysis_run_id or _analysis_run_id_for_step(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            step=step,
                            step_results_by_id=step_results_by_id,
                            required=True,
                        )
                        dossier_topic_ids = _required_analysis_topic_ids(
                            conn,
                            run_id=rid,
                            step_id=step_id,
                            analysis_run_id=dossier_analysis_run_id,
                            accepted_statuses=_accepted_analysis_run_statuses(step),
                        )
                    dossier_sync_args: dict[str, Any] = {
                        "run_id": rid,
                        "limit": int(step.get("limit", 8)),
                        "dry_run": dry_run,
                    }
                    if dossier_topic_ids is not None:
                        dossier_sync_args["topic_ids"] = dossier_topic_ids
                    if dossier_analysis_run_id is not None:
                        dossier_sync_args["analysis_run_id"] = dossier_analysis_run_id
                    result = sync_active_topics_to_dossiers(conn, **dossier_sync_args)
                    for topic_result in result.get("topic_results", []):
                        if not isinstance(topic_result, dict):
                            continue
                        topic_id = str(topic_result.get("topic_id") or "")
                        dossier_id = str(topic_result.get("dossier_id") or "")
                        if topic_id and dossier_id:
                            dossier_ids_by_topic[topic_id] = dossier_id
                elif step_type == "dossier.sync_topic":
                    topic_id = str(step["topic_id"])
                    if dry_run:
                        result = {
                            "status": "planned",
                            "dry_run": True,
                            "topic_id": topic_id,
                            "dossier_id": f"planned:{topic_id}",
                            "golden_case_id": (
                                str(step.get("golden_case_id") or "").strip() or None
                            ),
                        }
                    else:
                        result = sync_topic_to_dossier(
                            conn,
                            topic_id=topic_id,
                            run_id=rid,
                            golden_case_id=(
                                str(step.get("golden_case_id") or "").strip() or None
                            ),
                        )
                    dossier_id = str(result.get("dossier_id") or "")
                    if not dossier_id:
                        raise ValueError(f"dossier sync did not resolve topic: {topic_id}")
                    dossier_ids_by_topic[topic_id] = dossier_id
                elif step_type == "golden_dossier.finalize":
                    dossier_id = str(step.get("dossier_id") or "")
                    dossier_topic_id = str(step.get("dossier_topic_id") or "")
                    if not dossier_id and dossier_topic_id:
                        dossier_id = dossier_ids_by_topic.get(dossier_topic_id, "")
                    if not dry_run and not dossier_id and dossier_topic_id:
                        dossier_row = conn.execute(
                            """
                            SELECT id FROM research_dossiers
                            WHERE primary_topic_id=?
                            ORDER BY updated_at DESC, id ASC
                            LIMIT 1
                            """,
                            (dossier_topic_id,),
                        ).fetchone()
                        if dossier_row is not None:
                            dossier_id = str(dossier_row[0])
                    if not dossier_id:
                        raise ValueError("golden dossier id or dossier_topic_id is required")
                    if dry_run:
                        result = {
                            "status": "planned",
                            "dry_run": True,
                            "case_id": str(step["case_id"]),
                            "dossier_id": dossier_id,
                            "artifact_dir": str(
                                artifact_dir
                                / str(step.get("artifact_slug") or "golden-dossier")
                            ),
                        }
                    else:
                        golden_artifact_dir = artifact_dir / str(
                            step.get("artifact_slug") or "golden-dossier"
                        )
                        formal_executor = None
                        integrity_key = str(
                            os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY") or ""
                        ).encode("utf-8")
                        if integrity_key:
                            try:
                                formal_executor = (
                                    build_production_formal_revision_executor(
                                        config_path=root
                                        / "config"
                                        / "research-agents.yaml",
                                        invocation_journal=GovernedInvocationJournal(
                                            golden_artifact_dir
                                            / "governance"
                                            / "invocations.jsonl",
                                            integrity_key,
                                        ),
                                    )
                                )
                            except (OSError, TypeError, ValueError, KeyError):
                                formal_executor = None
                        result = finalize_golden_dossier_run(
                            conn,
                            run_id=rid,
                            case_id=str(step["case_id"]),
                            dossier_id=dossier_id,
                            artifact_dir=golden_artifact_dir,
                            config_path=root / step.get("config_path", "config/golden-dossiers.yaml"),
                            formal_revision_executor=formal_executor,
                        )
                        if result.get("status") != "pass":
                            status = "blocked_quality_gate"
                elif step_type == "foresight.promote_candidates":
                    result = promote_foresight_candidates(
                        conn,
                        artifact_dir=artifact_dir,
                        config_path=root
                        / step.get(
                            "config_path",
                            "config/research-agents.yaml",
                        ),
                        integrity_key=str(
                            os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY")
                            or ""
                        ).encode("utf-8"),
                        dry_run=dry_run,
                        limit=int(step.get("limit", 20)),
                    )
                elif step_type == "codex.noop":
                    result = {"status": "skipped", "dry_run": dry_run}
                elif step_type == "codex.rerank":
                    result = rerank_with_codex(
                        conn,
                        trace_path=artifact_dir / f"codex-{step['id']}.jsonl",
                        dry_run=dry_run,
                        limit=step.get("limit", 50),
                    )
                elif step_type == "codex.exec":
                    result = run_codex_exec(
                        step["prompt"],
                        trace_path=artifact_dir / f"codex-{step['id']}.jsonl",
                        dry_run=dry_run,
                    )
                else:
                    raise ValueError(f"unknown step type: {step_type}")
                step_results_by_id[step_id] = result
                conn.commit()
                completion = _append_step_completed(
                    trace_path=trace_path,
                    artifact_dir=artifact_dir,
                    step_id=step_id,
                    result=result,
                    step_index=step_index,
                )
                required_result_statuses = [
                    str(item).strip().lower()
                    for item in step.get("required_result_statuses", [])
                    if str(item).strip()
                ]
                actual_result_status = str(result.get("status") or "pass").strip().lower()
                result_minimum_failures = _required_result_minimum_failures(
                    result,
                    step.get("required_result_minimums"),
                )
                status_gate_failed = bool(
                    required_result_statuses
                    and actual_result_status not in required_result_statuses
                )
                if status_gate_failed or result_minimum_failures:
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.receipt_withheld",
                            "step_id": step_id,
                            "step_index": step_index,
                            "result_status": result.get("status"),
                            "at": utc_now(),
                        },
                    )
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.quality_gate_blocked",
                            "step_id": step_id,
                            "step_index": step_index,
                            "actual_status": actual_result_status,
                            "required_statuses": required_result_statuses,
                            "result_minimum_failures": result_minimum_failures,
                            "at": utc_now(),
                        },
                    )
                    status = "blocked_quality_gate"
                    break
                if _result_allows_resume_receipt(result, step=step):
                    receipt_path = _write_step_receipt(
                        artifact_dir=artifact_dir,
                        contract_id=contract_id,
                        step=step,
                        step_index=step_index,
                        step_id=step_id,
                        input_sha256=input_sha256,
                        completion=completion,
                    )
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.receipt_written",
                            "step_id": step_id,
                            "step_index": step_index,
                            "receipt": str(receipt_path.relative_to(artifact_dir)),
                            "at": utc_now(),
                        },
                    )
                else:
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.receipt_withheld",
                            "step_id": step_id,
                            "step_index": step_index,
                            "result_status": result.get("status"),
                            "at": utc_now(),
                        },
                    )
            except Exception as exc:  # keep unrelated sources inspectable
                status = "failed"
                append_jsonl(trace_path, {"event": "step.failed", "step_id": step.get("id"), "error": str(exc), "at": utc_now()})
                break

        _finish_run(conn, rid, status)
        conn.commit()
        if context.database_url:
            pg_export = mirror_sqlite_to_postgres(
                sqlite_path=capsule,
                database_url=context.database_url,
            )
            append_jsonl(trace_path, {"event": "postgres.mirrored", "result": pg_export, "at": utc_now()})
            if pg_export.get("status") != "pass":
                status = "failed"
                _finish_run(conn, rid, status)
                conn.commit()
                append_jsonl(
                    trace_path,
                    {
                        "event": "postgres.mirror_failed",
                        "result": pg_export,
                        "at": utc_now(),
                    },
                )
        if runtime_state_db is not None and not dry_run:
            state_export = export_capsule_to_runtime_state(
                capsule_db=capsule,
                runtime_state_db=runtime_state_db,
            )
            append_jsonl(trace_path, {"event": "runtime_state.exported", "result": state_export, "at": utc_now()})
        elif runtime_state_db is not None:
            append_jsonl(
                trace_path,
                {
                    "event": "runtime_state.export_skipped",
                    "reason": "dry_run",
                    "runtime_state_db": str(runtime_state_db),
                    "capsule_db": str(capsule),
                    "at": utc_now(),
                },
            )
        summary = {"run_id": rid, "status": status, "artifact_dir": str(artifact_dir), "trace_path": str(trace_path)}
        write_json(artifact_dir / "summary.json", summary)
        append_jsonl(trace_path, {"event": "run.finished", **summary, "at": utc_now()})
        return summary
    finally:
        conn.close()
