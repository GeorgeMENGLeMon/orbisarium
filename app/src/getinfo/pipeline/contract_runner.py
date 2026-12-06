from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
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
from getinfo.collectors.target_radar import (
    collect_target_radar_public_sources,
    quality_gate_target_radar_events,
)
from getinfo.collectors.x_sources import collect_x_sources
from getinfo.dossiers.golden_runtime import finalize_golden_dossier_run
from getinfo.dossiers.topic_sync import sync_topic_to_dossier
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
from getinfo.intelligence.exploration_loop import (
    hydrate_registered_expert_corpus,
    run_exploration_loop,
)
from getinfo.intelligence.exploration_scheduler import schedule_exploration_backlog
from getinfo.intelligence.information_neurons import build_information_neurons
from getinfo.intelligence.research_blackboard import compile_research_blackboard, schedule_blackboard_exploration_tasks
from getinfo.intelligence.research_expansion import run_research_expansion
from getinfo.intelligence.research_action_loop import run_research_action_loop
from getinfo.intelligence.research_institute_loop import run_research_institute_loop
from getinfo.intelligence.research_invention import run_research_invention
from getinfo.intelligence.workflow_improvements import propose_workflow_improvements
from getinfo.intelligence.signal_promotion import promote_analysis_ready_signals
from getinfo.intelligence.skill_factory import run_skill_factory_loop
from getinfo.intelligence.source_universe import plan_source_universe_coverage
from getinfo.intelligence.target_radar import (
    bind_target_radar_activity,
    sync_target_radar_registry,
)
from getinfo.intelligence.target_radar_analysis import analyze_target_radar_daily
from getinfo.intelligence.topics import assign_topics_and_backfill
from getinfo.integrations.zotero import (
    build_zotero_queue_manifest_from_sqlite,
    persist_zotero_queue,
    validate_zotero_queue_artifacts,
)
from getinfo.codex_supervisor.runner import run_codex_exec
from getinfo.pipeline.preflight import PreflightError, run_preflight
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.llm_rerank import rerank_with_codex
from getinfo.ranking.ranker import score_candidates
from getinfo.reporting.family import build_report_family
from getinfo.reporting.source_health import build_source_health_summary
from getinfo.reporting.target_radar import (
    assess_target_radar_provider_status,
    build_target_radar_daily_report,
)
from getinfo.runtime.db import init_runtime_database, mirror_sqlite_to_postgres
from getinfo.runtime.context import RuntimeContext
from getinfo.runtime.expert_corpus_activation import (
    run_expert_corpus_activation,
    run_expert_corpus_audit,
)
from getinfo.runtime.exploration_task_hygiene import normalize_exploration_task_queries_conn
from getinfo.runtime.source_registry_promotion_apply import apply_source_registry_promotion
from getinfo.runtime.source_registry_promotion_smoke import run_source_registry_promotion_smoke
from getinfo.runtime.state import (
    export_capsule_to_runtime_state,
    import_runtime_state_to_capsule,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources
from getinfo.studyos.draft_queue import export_reports_to_studyos
from getinfo.utils import append_jsonl, load_data, new_run_id, run_dir, utc_now, write_json


_TRACE_LIST_LIMIT = 100
_TRACE_PREVIEW_ITEMS = 5
_TRACE_TEXT_LIMIT = 4_000
_STEP_RECEIPT_VERSION = 2
_RECEIPT_PRODUCER = "getinfo.contract_runner.v2"
_EXECUTION_FINGERPRINT_DIRS = (
    "src/getinfo",
    "config",
    "harness",
    ".codex/skills",
)


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _integrity_key() -> bytes | None:
    raw = os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY", "").strip()
    if not raw:
        return None
    try:
        key = bytes.fromhex(raw)
    except ValueError:
        key = raw.encode("utf-8")
    return key if len(key) >= 32 else None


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


def _step_result_quality_gate(
    step: dict[str, Any],
    result: dict[str, Any],
) -> tuple[str, list[str], list[dict[str, Any]]]:
    required_statuses = [
        str(item).strip().lower()
        for item in step.get("required_result_statuses", [])
        if str(item).strip()
    ]
    actual_status = str(result.get("status") or "pass").strip().lower()
    minimum_failures = _required_result_minimum_failures(
        result,
        step.get("required_result_minimums"),
    )
    return actual_status, required_statuses, minimum_failures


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


def _postgres_projection_scope(
    contract: dict[str, Any],
) -> tuple[str, tuple[str, ...] | None]:
    raw = contract.get("postgres_projection")
    if raw is None:
        return "full", None
    if not isinstance(raw, dict):
        raise ValueError("contract postgres_projection must be a mapping")
    scope = str(raw.get("scope") or "scoped").strip() or "scoped"
    raw_tables = raw.get("tables")
    if raw_tables is None:
        return scope, None
    if not isinstance(raw_tables, list):
        raise ValueError("contract postgres_projection.tables must be a list")
    tables: list[str] = []
    for value in raw_tables:
        table = str(value or "").strip()
        if not table:
            raise ValueError(
                "contract postgres_projection.tables cannot contain empty values"
            )
        if table not in tables:
            tables.append(table)
    if not tables:
        raise ValueError("contract postgres_projection.tables cannot be empty")
    return scope, tuple(tables)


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


def _attempt_manifest_path(artifact_dir: Path, attempt_number: int) -> Path:
    return artifact_dir / "attempts" / f"{attempt_number:03d}" / "attempt.json"


def _begin_attempt(
    *,
    artifact_dir: Path,
    run_id: str,
    contract_id: str,
    execution_sha256: str,
    dry_run: bool,
) -> dict[str, Any]:
    existing_paths = sorted((artifact_dir / "attempts").glob("[0-9][0-9][0-9]/attempt.json"))
    previous_sha256: str | None = None
    if existing_paths:
        previous_path = existing_paths[-1]
        try:
            previous = json.loads(previous_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}
        if isinstance(previous, dict) and previous.get("status") == "running":
            previous = {
                **previous,
                "status": "interrupted",
                "finished_at": utc_now(),
                "interruption_reason": "superseded_by_resume",
            }
            _write_json_atomic(previous_path, previous)
        previous_sha256 = _artifact_digest(previous_path)["sha256"]
    attempt_number = len(existing_paths) + 1
    attempt_id = f"attempt-{attempt_number:03d}"
    payload = {
        "schema_version": 1,
        "producer": _RECEIPT_PRODUCER,
        "attempt_id": attempt_id,
        "attempt_number": attempt_number,
        "run_id": run_id,
        "contract_id": contract_id,
        "mode": "fixture" if dry_run else "live",
        "execution_sha256": execution_sha256,
        "status": "running",
        "started_at": utc_now(),
        "finished_at": None,
        "previous_attempt_sha256": previous_sha256,
        "resumed_step_count": 0,
        "executed_step_count": 0,
    }
    path = _attempt_manifest_path(artifact_dir, attempt_number)
    _write_json_atomic(path, payload)
    return {**payload, "path": str(path)}


def _finish_attempt(
    attempt: dict[str, Any],
    *,
    status: str,
    resumed_step_count: int,
    executed_step_count: int,
    finished_at: str | None = None,
) -> dict[str, Any]:
    path = Path(str(attempt["path"]))
    payload = {
        name: value
        for name, value in attempt.items()
        if name != "path"
    }
    payload.update(
        {
            "status": status,
            "finished_at": finished_at or utc_now(),
            "resumed_step_count": resumed_step_count,
            "executed_step_count": executed_step_count,
        }
    )
    _write_json_atomic(path, payload)
    return {**payload, "path": str(path)}


def _result_allows_resume_receipt(result: dict[str, Any]) -> bool:
    status = str(result.get("status") or "pass").strip().lower()
    if status.startswith(("fail", "block", "error", "timeout", "interrupt")):
        return False
    return status not in {"skipped_missing_credentials", "skipped_provider_unavailable"}


def _resolve_zotero_dossier_id(
    connection: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str | None,
) -> str:
    requested = str(dossier_id or "").strip()
    if requested:
        return requested
    rows = connection.execute(
        """
        SELECT id
        FROM research_dossiers
        WHERE primary_topic_id=?
        ORDER BY id ASC
        """,
        (topic_id,),
    ).fetchall()
    if not rows:
        raise ValueError(f"zotero.queue found no research dossier for topic {topic_id}")
    if len(rows) != 1:
        raise ValueError(
            f"zotero.queue found ambiguous research dossiers for topic {topic_id}; "
            "provide dossier_id or a verified dossier.sync_topic result"
        )
    return str(rows[0][0])


def _write_step_receipt(
    *,
    artifact_dir: Path,
    run_id: str,
    contract_id: str,
    execution_sha256: str,
    step: dict[str, Any],
    step_index: int,
    step_id: str,
    input_sha256: str,
    completion: dict[str, Any],
    attempt_number: int,
) -> Path:
    receipt_path = _step_receipt_path(artifact_dir, step_index=step_index, step_id=step_id)
    _write_json_atomic(
        receipt_path,
        {
            "schema_version": _STEP_RECEIPT_VERSION,
            "producer": _RECEIPT_PRODUCER,
            "status": "completed",
            "run_id": run_id,
            "contract_id": contract_id,
            "execution_sha256": execution_sha256,
            "step_index": step_index,
            "step_id": step_id,
            "step_type": step.get("type"),
            "input_sha256": input_sha256,
            "produced_attempt_number": attempt_number,
            "result_artifact": completion["_detail_artifact"],
            "result_sha256": completion["_detail_sha256"],
            "completed_at": utc_now(),
        },
    )
    return receipt_path


def _load_valid_step_receipt(
    *,
    artifact_dir: Path,
    run_id: str,
    contract_id: str,
    execution_sha256: str,
    step_index: int,
    step_id: str,
    input_sha256: str,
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
        "producer": _RECEIPT_PRODUCER,
        "status": "completed",
        "run_id": run_id,
        "contract_id": contract_id,
        "execution_sha256": execution_sha256,
        "step_index": step_index,
        "step_id": step_id,
        "input_sha256": input_sha256,
    }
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
    if not _result_allows_resume_receipt(result):
        return None, "receipt_result_not_resumable", receipt
    return result, None, receipt


def _artifact_digest(path: Path) -> dict[str, Any]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return {
        "path": str(path.name),
        "sha256": digest.hexdigest(),
        "size_bytes": size,
    }


def _write_run_receipt(
    *,
    artifact_dir: Path,
    run_id: str,
    contract_id: str,
    status: str,
    dry_run: bool,
    execution_sha256: str,
    steps: list[dict[str, Any]],
    started_at: str,
    finished_at: str,
    projection_status: str,
    projection_blockers: list[str],
    final_attempt_number: int,
) -> Path:
    step_receipts: list[dict[str, Any]] = []
    for step_index, step in enumerate(steps):
        step_id = str(step.get("id") or step.get("type") or f"step-{step_index}")
        path = _step_receipt_path(
            artifact_dir,
            step_index=step_index,
            step_id=step_id,
        )
        if not path.is_file():
            continue
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not (
            receipt.get("schema_version") == _STEP_RECEIPT_VERSION
            and receipt.get("producer") == _RECEIPT_PRODUCER
            and receipt.get("run_id") == run_id
            and receipt.get("contract_id") == contract_id
            and receipt.get("execution_sha256") == execution_sha256
            and receipt.get("step_index") == step_index
            and receipt.get("step_id") == step_id
        ):
            continue
        digest = _artifact_digest(path)
        step_receipts.append(
            {
                "step_index": receipt.get("step_index"),
                "step_id": receipt.get("step_id"),
                "step_type": receipt.get("step_type"),
                "input_sha256": receipt.get("input_sha256"),
                "receipt_path": str(path.relative_to(artifact_dir)),
                "receipt_sha256": digest["sha256"],
            }
        )
    attempt_receipts: list[dict[str, Any]] = []
    for path in sorted((artifact_dir / "attempts").glob("[0-9][0-9][0-9]/attempt.json")):
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(receipt, dict):
            continue
        digest = _artifact_digest(path)
        attempt_receipts.append(
            {
                "attempt_number": receipt.get("attempt_number"),
                "attempt_id": receipt.get("attempt_id"),
                "status": receipt.get("status"),
                "receipt_path": str(path.relative_to(artifact_dir)),
                "receipt_sha256": digest["sha256"],
            }
        )
    payload = {
        "schema_version": 2,
        "producer": _RECEIPT_PRODUCER,
        "run_id": run_id,
        "contract_id": contract_id,
        "mode": "fixture" if dry_run else "live",
        "status": status,
        "execution_sha256": execution_sha256,
        "step_count": len(steps),
        "completed_step_count": len(step_receipts),
        "steps": step_receipts,
        "summary": _artifact_digest(artifact_dir / "summary.json"),
        "trace": _artifact_digest(artifact_dir / "trace.jsonl"),
        "capsule": _artifact_digest(artifact_dir / "run.sqlite"),
        "started_at": started_at,
        "finished_at": finished_at,
        "projection_status": projection_status,
        "projection_blockers": list(projection_blockers),
        "attempt_count": len(attempt_receipts),
        "final_attempt_number": final_attempt_number,
        "attempts": attempt_receipts,
    }
    key = _integrity_key()
    if key is not None:
        payload["integrity"] = {
            "algorithm": "hmac-sha256",
            "signature": hmac.new(
                key,
                _canonical_json(payload).encode("utf-8"),
                hashlib.sha256,
            ).hexdigest(),
        }
    receipt_path = artifact_dir / "run-receipt.json"
    _write_json_atomic(receipt_path, payload)
    return receipt_path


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
    for source_result in result.get("sources", []):
        source_id = source_result.get("source_id")
        if not source_id:
            continue
        _update_source_health(conn, source_id, run_id, source_result.get("status") == "pass")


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
) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    context = runtime_context or RuntimeContext.from_environment(root)
    runtime_profile = context.profile
    contract_file = Path(contract_path).expanduser().resolve()
    contract = load_data(contract_file)
    contract_id = str(contract.get("id") or "unknown")
    rid = run_id or new_run_id(contract.get("id", "run"))
    artifact_dir = run_dir(rid, context.artifact_root)
    trace_path = artifact_dir / "trace.jsonl"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    execution_sha256 = _execution_fingerprint(
        root=root,
        contract_path=contract_file,
        contract=contract,
    )
    attempt = _begin_attempt(
        artifact_dir=artifact_dir,
        run_id=rid,
        contract_id=contract_id,
        execution_sha256=execution_sha256,
        dry_run=dry_run,
    )
    attempt_number = int(attempt["attempt_number"])
    run_started_at = utc_now()

    append_jsonl(
        trace_path,
        {
            "event": "attempt.started",
            "run_id": rid,
            "contract_id": contract_id,
            "attempt_number": attempt_number,
            "attempt_id": attempt["attempt_id"],
            "previous_attempt_sha256": attempt.get("previous_attempt_sha256"),
            "at": attempt["started_at"],
        },
    )
    append_jsonl(
        trace_path,
        {
            "event": "run.started",
            "run_id": rid,
            "contract": contract.get("id"),
            "mode": "fixture" if dry_run else "live",
            "attempt_number": attempt_number,
            "at": run_started_at,
        },
    )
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
        finished_attempt = _finish_attempt(
            attempt,
            status="failed_preflight",
            resumed_step_count=0,
            executed_step_count=0,
        )
        append_jsonl(
            trace_path,
            {
                "event": "attempt.finished",
                "run_id": rid,
                "attempt_number": attempt_number,
                "status": "failed_preflight",
                "at": finished_attempt["finished_at"],
            },
        )
        return {
            "run_id": rid,
            "status": "failed_preflight",
            "artifact_dir": str(artifact_dir),
            "attempt_number": attempt_number,
        }
    append_jsonl(
        trace_path,
        {"event": "preflight.passed", "checks": checks, "at": utc_now()},
    )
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
    runtime_state_db = context.runtime_state_db
    runtime_state_projection = _runtime_state_import_projection(contract)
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
        resumed_step_count = 0
        executed_step_count = 0
        append_jsonl(
            trace_path,
            {
                "event": "run.execution_fingerprint",
                "sha256": execution_sha256,
                "receipt_schema_version": _STEP_RECEIPT_VERSION,
                "at": utc_now(),
            },
        )
        for step_index, step in enumerate(contract.get("steps", [])):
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
            resumed_result, invalid_reason, receipt = _load_valid_step_receipt(
                artifact_dir=artifact_dir,
                run_id=rid,
                contract_id=contract_id,
                execution_sha256=execution_sha256,
                step_index=step_index,
                step_id=step_id,
                input_sha256=input_sha256,
            )
            if resumed_result is not None and step_type == "zotero.queue":
                if dry_run:
                    resumed_result = None
                    invalid_reason = "zotero_dry_run_requires_database_revalidation"
                else:
                    zotero_invalid_reason = validate_zotero_queue_artifacts(
                        resumed_result,
                        artifact_dir=artifact_dir,
                        connection=conn,
                    )
                    if zotero_invalid_reason:
                        resumed_result = None
                        invalid_reason = zotero_invalid_reason
            if resumed_result is not None:
                resumed_step_count += 1
                if step_type == "dossier.sync_topic":
                    topic_id = str(resumed_result.get("topic_id") or step.get("topic_id") or "")
                    dossier_id = str(resumed_result.get("dossier_id") or "")
                    if topic_id and dossier_id:
                        dossier_ids_by_topic[topic_id] = dossier_id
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
            executed_step_count += 1
            gated_result = _step_runtime_gate_result(step, runtime_profile)
            if gated_result is not None:
                completion = _append_step_completed(
                    trace_path=trace_path,
                    artifact_dir=artifact_dir,
                    step_id=step_id,
                    result=gated_result,
                    step_index=step_index,
                )
                actual_result_status, required_result_statuses, result_minimum_failures = (
                    _step_result_quality_gate(step, gated_result)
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
                            "result_status": gated_result.get("status"),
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
                if _result_allows_resume_receipt(gated_result):
                    receipt_path = _write_step_receipt(
                        artifact_dir=artifact_dir,
                        run_id=rid,
                        contract_id=contract_id,
                        execution_sha256=execution_sha256,
                        step=step,
                        step_index=step_index,
                        step_id=step_id,
                        input_sha256=input_sha256,
                        completion=completion,
                        attempt_number=attempt_number,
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
                            "result_status": gated_result.get("status"),
                            "at": utc_now(),
                        },
                    )
                    if status == "passed":
                        status = "partial_quality_failure"
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.degraded",
                            "step_id": step_id,
                            "step_index": step_index,
                            "result_status": gated_result.get("status"),
                            "run_status": status,
                            "at": utc_now(),
                        },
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
                    result = collect_x_sources(
                        conn,
                        artifact_dir=artifact_dir,
                        source_types=source_types,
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
                elif step_type == "collector.source_coverage":
                    source_types = tuple(step.get("source_types") or ())
                    source_ids = tuple(str(item) for item in step.get("source_ids") or ())
                    result = collect_source_coverage(
                        conn,
                        artifact_dir=artifact_dir,
                        source_types=source_types or ("personal_blog", "community_search", "community_forum", "developer_qna", "github_discussions", "developer_events", "developer_platform", "university_lab_news", "official_blog"),
                        source_ids=source_ids,
                        limit_per_source=int(step.get("limit_per_source", 3)),
                        dry_run=dry_run,
                        run_id=rid,
                    )
                    _record_collector_results(conn, rid, result)
                elif step_type == "collector.target_radar_public":
                    result = collect_target_radar_public_sources(
                        conn,
                        artifact_dir=artifact_dir,
                        run_id=rid,
                        limit_per_source=int(step.get("limit_per_source", 3)),
                        dry_run=dry_run,
                    )
                    _record_collector_results(conn, rid, result)
                elif step_type == "target_radar.sync":
                    result = (
                        {
                            "status": "pass",
                            "dry_run": True,
                            "person_count": 18,
                            "lab_count": 22,
                            "target_count": 40,
                        }
                        if dry_run
                        else sync_target_radar_registry(conn, repo_root=root)
                    )
                elif step_type == "target_radar.quality_gate":
                    result = (
                        {
                            "status": "pass",
                            "dry_run": True,
                            "quarantined_event_count": 0,
                            "successful_rejected_receipt_count_after": 0,
                        }
                        if dry_run
                        else quality_gate_target_radar_events(
                            conn,
                            run_id=rid,
                        )
                    )
                elif step_type == "target_radar.bind":
                    result = (
                        {
                            "status": "pass",
                            "dry_run": True,
                            "inserted_binding_count": 0,
                        }
                        if dry_run
                        else bind_target_radar_activity(conn)
                    )
                elif step_type == "target_radar.analyze":
                    result = (
                        {
                            "status": "pass",
                            "dry_run": True,
                            "analysisStatus": "planned",
                        }
                        if dry_run
                        else analyze_target_radar_daily(
                            conn,
                            artifact_dir=artifact_dir,
                            run_id=rid,
                            now=(str(step["now"]) if step.get("now") else None),
                            selection_limit=int(step.get("selection_limit", 20)),
                            selection_minimum=int(step.get("selection_minimum", 15)),
                        )
                    )
                elif step_type == "target_radar.report":
                    if dry_run:
                        result = {
                            "status": "pass",
                            "dry_run": True,
                            "selection_minimum": int(step.get("selection_minimum", 15)),
                            "selection_limit": int(step.get("selection_limit", 20)),
                        }
                    else:
                        analysis_path = artifact_dir / "target-radar-analysis.json"
                        analysis = (
                            json.loads(analysis_path.read_text(encoding="utf-8"))
                            if analysis_path.is_file()
                            else None
                        )
                        provider_status = (
                            analysis.get("providerStatus")
                            if isinstance(analysis, dict)
                            and isinstance(analysis.get("providerStatus"), dict)
                            else assess_target_radar_provider_status(
                                probe=bool(step.get("probe_providers", True))
                            )
                        )
                        result = build_target_radar_daily_report(
                            conn,
                            artifact_dir=artifact_dir,
                            now=(str(step["now"]) if step.get("now") else None),
                            provider_status=provider_status,
                            analysis=analysis,
                            selection_limit=int(step.get("selection_limit", 20)),
                            selection_minimum=int(step.get("selection_minimum", 15)),
                        )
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
                    if "lane_ids" in step:
                        invention_args["lanes"] = tuple(
                            str(item) for item in step.get("lane_ids") or [] if str(item).strip()
                        )
                    result = run_research_invention(conn, **invention_args)
                elif step_type == "workflow_improvement.propose":
                    result = propose_workflow_improvements(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        limit=int(step.get("limit", 20)),
                    )
                elif step_type == "research_institute.loop":
                    result = run_research_institute_loop(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 5)),
                        min_portfolio_score=float(step.get("min_portfolio_score", 45.0)),
                    )
                elif step_type == "research_actions.execute":
                    result = run_research_action_loop(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        topic_limit=int(step.get("topic_limit", 5)),
                        action_limit=int(step.get("action_limit", 20)),
                        max_rounds=int(step.get("max_rounds", 2)),
                        ai_mode=_effective_ai_mode(step, dry_run=dry_run),
                    )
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
                    )
                elif step_type == "exploration.execute":
                    max_wall_seconds = step.get("max_wall_seconds")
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
                        topic_ids=tuple(str(item) for item in step.get("topic_ids", ())) or None,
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
                    if "lane_ids" in step:
                        daily_args["lanes"] = tuple(
                            str(item) for item in step.get("lane_ids") or [] if str(item).strip()
                        )
                    result = run_daily_heavy_analysis(conn, **daily_args)
                elif step_type == "signal.promote_analysis_ready":
                    result = promote_analysis_ready_signals(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        min_score=float(step.get("min_score", 65.0)),
                        min_analysis_score=float(step.get("min_analysis_score", 0.75)),
                        limit=int(step.get("limit", 50)),
                        current_run_only=bool(step.get("current_run_only", False)),
                    )
                elif step_type in {
                    "experiment.lifecycle",
                    "experiment.compile",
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
                    result = build_report_family(
                        conn,
                        run_id=rid,
                        artifact_dir=artifact_dir,
                        project_root=root,
                        products_path=root / step.get("products_path", "config/output-products.yaml"),
                        product_ids=product_ids,
                        report_root=context.report_root,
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
                elif step_type == "zotero.queue":
                    dossier_topic_id = str(
                        step.get("dossier_topic_id") or step.get("topic_id") or ""
                    ).strip()
                    topic_id = str(step.get("topic_id") or dossier_topic_id).strip()
                    dossier_id = str(step.get("dossier_id") or "").strip()
                    if not dossier_id and dossier_topic_id:
                        dossier_id = dossier_ids_by_topic.get(dossier_topic_id, "")
                    if not topic_id:
                        raise ValueError(
                            "zotero.queue requires topic_id or dossier_topic_id"
                        )
                    dossier_id = _resolve_zotero_dossier_id(
                        conn,
                        topic_id=topic_id,
                        dossier_id=dossier_id,
                    )
                    if dry_run:
                        manifest = build_zotero_queue_manifest_from_sqlite(
                            conn,
                            topic_id=topic_id,
                            dossier_id=dossier_id,
                            run_id=rid,
                            studyos_note_path=(
                                str(step.get("studyos_note_path") or "").strip() or None
                            ),
                            reading_state=(
                                str(step.get("reading_state") or "unread").strip()
                                or "unread"
                            ),
                            credentials_available=bool(
                                step.get("credentials_available", False)
                            ),
                            api_available=bool(step.get("api_available", False)),
                        )
                        result = {
                            "status": "planned",
                            "dry_run": True,
                            "topic_id": topic_id,
                            "dossier_id": dossier_id,
                            "record_count": len(manifest.records),
                            "queue_id": manifest.queue_id,
                            "queue_manifest_sha256": manifest.manifest_sha256,
                            "planned_queue_status": manifest.status,
                            "research_blocking": False,
                        }
                    else:
                        queue_receipt = persist_zotero_queue(
                            conn,
                            topic_id=topic_id,
                            dossier_id=dossier_id,
                            run_id=rid,
                            artifact_dir=(
                                artifact_dir
                                / str(step.get("artifact_slug") or "zotero-queue")
                            ),
                            studyos_note_path=(
                                str(step.get("studyos_note_path") or "").strip() or None
                            ),
                            reading_state=(
                                str(step.get("reading_state") or "unread").strip()
                                or "unread"
                            ),
                            credentials_available=bool(
                                step.get("credentials_available", False)
                            ),
                            api_available=bool(step.get("api_available", False)),
                        )
                        result = queue_receipt.model_dump(mode="json")
                elif step_type == "dossier.sync_topic":
                    topic_id = str(step["topic_id"])
                    if dry_run:
                        dossier_rows = conn.execute(
                            """
                            SELECT id
                            FROM research_dossiers
                            WHERE primary_topic_id=?
                            ORDER BY id ASC
                            """,
                            (topic_id,),
                        ).fetchall()
                        if len(dossier_rows) > 1:
                            raise ValueError(
                                "dossier.sync_topic found ambiguous research dossiers "
                                f"for topic {topic_id}; provide a unique persisted binding"
                            )
                        dossier_id = (
                            str(dossier_rows[0][0])
                            if dossier_rows
                            else f"planned:{topic_id}"
                        )
                        result = {
                            "status": "planned",
                            "dry_run": True,
                            "topic_id": topic_id,
                            "dossier_id": dossier_id,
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
                        result = finalize_golden_dossier_run(
                            conn,
                            run_id=rid,
                            case_id=str(step["case_id"]),
                            dossier_id=dossier_id,
                            artifact_dir=artifact_dir / str(step.get("artifact_slug") or "golden-dossier"),
                            config_path=root / step.get("config_path", "config/golden-dossiers.yaml"),
                        )
                        if result.get("status") != "pass":
                            status = "blocked_quality_gate"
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
                conn.commit()
                completion = _append_step_completed(
                    trace_path=trace_path,
                    artifact_dir=artifact_dir,
                    step_id=step_id,
                    result=result,
                    step_index=step_index,
                )
                actual_result_status, required_result_statuses, result_minimum_failures = (
                    _step_result_quality_gate(step, result)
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
                if _result_allows_resume_receipt(result):
                    receipt_path = _write_step_receipt(
                        artifact_dir=artifact_dir,
                        run_id=rid,
                        contract_id=contract_id,
                        execution_sha256=execution_sha256,
                        step=step,
                        step_index=step_index,
                        step_id=step_id,
                        input_sha256=input_sha256,
                        completion=completion,
                        attempt_number=attempt_number,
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
                    if status == "passed":
                        status = "partial_quality_failure"
                    append_jsonl(
                        trace_path,
                        {
                            "event": "step.degraded",
                            "step_id": step_id,
                            "step_index": step_index,
                            "result_status": result.get("status"),
                            "run_status": status,
                            "at": utc_now(),
                        },
                    )
            except Exception as exc:  # keep unrelated sources inspectable
                status = "failed"
                append_jsonl(trace_path, {"event": "step.failed", "step_id": step.get("id"), "error": str(exc), "at": utc_now()})
                break

        _finish_run(conn, rid, status)
        conn.commit()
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
        projection_status = "not_configured"
        projection_blockers: list[str] = []
        projection_scope, projection_tables = _postgres_projection_scope(contract)
        if context.database_url and not dry_run:
            mirror_kwargs: dict[str, Any] = {
                "sqlite_path": capsule,
                "database_url": context.database_url,
            }
            if projection_tables is not None:
                mirror_kwargs["tables"] = projection_tables
            pg_export = mirror_sqlite_to_postgres(
                **mirror_kwargs,
            )
            append_jsonl(
                trace_path,
                {
                    "event": "postgres.mirrored",
                    "scope": projection_scope,
                    "requested_table_count": len(projection_tables or ()),
                    "result": pg_export,
                    "at": utc_now(),
                },
            )
            projection_status = str(pg_export.get("status") or "unknown").strip().lower()
            if projection_status != "pass":
                projection_blockers.append("postgres_projection_failed")
                if status == "passed":
                    status = "blocked_projection"
                _finish_run(conn, rid, status)
                if runtime_state_db is not None and not dry_run:
                    corrected_export = export_capsule_to_runtime_state(
                        capsule_db=capsule,
                        runtime_state_db=runtime_state_db,
                    )
                    append_jsonl(
                        trace_path,
                        {
                            "event": "runtime_state.projection_status_corrected",
                            "result": corrected_export,
                            "at": utc_now(),
                        },
                    )
                append_jsonl(
                    trace_path,
                    {
                        "event": "postgres.projection_blocked",
                        "result_status": projection_status,
                        "error_type": pg_export.get("error_type"),
                        "at": utc_now(),
                    },
                )
        elif context.database_url:
            projection_status = "skipped_dry_run"
        run_finished_at = utc_now()
        summary = {
            "schema_version": 2,
            "producer": _RECEIPT_PRODUCER,
            "run_id": rid,
            "contract_id": contract_id,
            "mode": "fixture" if dry_run else "live",
            "status": status,
            "execution_sha256": execution_sha256,
            "artifact_dir": str(artifact_dir),
            "trace_path": str(trace_path),
            "run_receipt_path": str(artifact_dir / "run-receipt.json"),
            "attempt_number": attempt_number,
            "attempt_id": attempt["attempt_id"],
            "started_at": run_started_at,
            "finished_at": run_finished_at,
            "projection_status": projection_status,
            "projection_blockers": projection_blockers,
            "projection_scope": projection_scope,
            "projection_requested_table_count": len(projection_tables or ()),
        }
        write_json(artifact_dir / "summary.json", summary)
        finished_attempt = _finish_attempt(
            attempt,
            status=status,
            resumed_step_count=resumed_step_count,
            executed_step_count=executed_step_count,
            finished_at=run_finished_at,
        )
        append_jsonl(
            trace_path,
            {
                "event": "attempt.finished",
                "run_id": rid,
                "attempt_number": attempt_number,
                "status": status,
                "resumed_step_count": resumed_step_count,
                "executed_step_count": executed_step_count,
                "at": finished_attempt["finished_at"],
            },
        )
        append_jsonl(trace_path, {"event": "run.finished", **summary, "at": run_finished_at})
        _write_run_receipt(
            artifact_dir=artifact_dir,
            run_id=rid,
            contract_id=contract_id,
            status=status,
            dry_run=dry_run,
            execution_sha256=execution_sha256,
            steps=[
                step for step in contract.get("steps", []) if isinstance(step, dict)
            ],
            started_at=run_started_at,
            finished_at=run_finished_at,
            projection_status=projection_status,
            projection_blockers=projection_blockers,
            final_attempt_number=attempt_number,
        )
        return summary
    finally:
        conn.close()
