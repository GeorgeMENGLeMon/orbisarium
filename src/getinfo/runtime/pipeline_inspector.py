from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any


_RUN_RECEIPT_PRODUCER = "getinfo.contract_runner.v2"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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


def _receipt_trust_status(receipt: dict[str, Any]) -> str:
    integrity = receipt.get("integrity") if isinstance(receipt.get("integrity"), dict) else {}
    signature = str(integrity.get("signature") or "")
    if not signature:
        return "unsigned"
    key = _integrity_key()
    if key is None:
        return "hmac_key_unavailable"
    if integrity.get("algorithm") != "hmac-sha256":
        return "hmac_invalid"
    unsigned = {name: value for name, value in receipt.items() if name != "integrity"}
    expected = hmac.new(
        key,
        _canonical_json(unsigned).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return "hmac_verified" if hmac.compare_digest(signature, expected) else "hmac_invalid"


def _read_mapping(path: Path) -> tuple[dict[str, Any], str | None]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, "missing"
    except (OSError, json.JSONDecodeError):
        return {}, "unreadable"
    if not isinstance(payload, dict):
        return {}, "not_mapping"
    return payload, None


def _read_trace(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    if not path.exists():
        return [], "missing"
    events: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    return events, "not_mapping"
                if payload.get("event") in {
                    "attempt.started",
                    "attempt.finished",
                    "run.started",
                    "run.execution_fingerprint",
                    "run.finished",
                    "preflight.failed",
                    "runtime.context",
                    "runtime_state.exported",
                    "postgres.mirrored",
                    "postgres.projection_blocked",
                }:
                    events.append(payload)
    except (OSError, json.JSONDecodeError):
        return events, "unreadable"
    return events, None


def _last_event(events: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(
        (event for event in reversed(events) if event.get("event") == name),
        {},
    )


def _validate_digest(
    *,
    artifact_dir: Path,
    label: str,
    reference: Any,
    blockers: list[str],
) -> None:
    if not isinstance(reference, dict):
        blockers.append(f"run_receipt_{label}_reference_missing")
        return
    relative = str(reference.get("path") or "").strip()
    expected_sha256 = str(reference.get("sha256") or "").strip()
    if not relative or not expected_sha256:
        blockers.append(f"run_receipt_{label}_reference_incomplete")
        return
    path = (artifact_dir / relative).resolve()
    try:
        path.relative_to(artifact_dir.resolve())
    except ValueError:
        blockers.append(f"run_receipt_{label}_outside_artifact_dir")
        return
    if not path.is_file():
        blockers.append(f"run_receipt_{label}_missing")
        return
    if _sha256(path) != expected_sha256:
        blockers.append(f"run_receipt_{label}_sha256_mismatch")


def _validate_step_receipt(
    *,
    artifact_dir: Path,
    step_reference: dict[str, Any],
    run_id: str,
    contract_id: str,
    execution_sha256: str,
    final_attempt_number: int,
) -> tuple[dict[str, Any], list[str]]:
    raw_step_index = step_reference.get("step_index")
    parsed_step_index = _safe_int(raw_step_index)
    step_index = parsed_step_index if parsed_step_index is not None else 0
    step_id = str(step_reference.get("step_id") or "")
    prefix = f"{raw_step_index}:{step_id}"
    blockers: list[str] = []
    if parsed_step_index is None:
        blockers.append(f"step_receipt_step_index_invalid:{prefix}")
    relative = str(step_reference.get("receipt_path") or "").strip()
    if not relative:
        return {}, [*blockers, f"step_receipt_path_missing:{prefix}"]
    receipt_path = (artifact_dir / relative).resolve()
    try:
        receipt_path.relative_to(artifact_dir.resolve())
    except ValueError:
        return {}, [f"step_receipt_outside_artifact_dir:{prefix}"]
    if not receipt_path.is_file():
        return {}, [f"step_receipt_missing:{prefix}"]
    if _sha256(receipt_path) != str(step_reference.get("receipt_sha256") or ""):
        blockers.append(f"step_receipt_sha256_mismatch:{prefix}")
    receipt, error = _read_mapping(receipt_path)
    if error:
        blockers.append(f"step_receipt_{error}:{prefix}")
        return {}, blockers
    expected = {
        "schema_version": 2,
        "producer": _RUN_RECEIPT_PRODUCER,
        "status": "completed",
        "run_id": run_id,
        "contract_id": contract_id,
        "execution_sha256": execution_sha256,
        "step_index": step_index,
        "step_id": step_id,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            blockers.append(f"step_receipt_{key}_mismatch:{prefix}")
    produced_attempt = _safe_int(receipt.get("produced_attempt_number"))
    if produced_attempt is None or not 1 <= produced_attempt <= final_attempt_number:
        blockers.append(f"step_receipt_attempt_invalid:{prefix}")
    result_relative = str(receipt.get("result_artifact") or "").strip()
    result_path = (artifact_dir / result_relative).resolve()
    try:
        result_path.relative_to(artifact_dir.resolve())
    except ValueError:
        blockers.append(f"step_receipt_result_outside_artifact_dir:{prefix}")
        result = {}
    else:
        result, result_error = _read_mapping(result_path)
        if result_error:
            blockers.append(f"step_receipt_result_{result_error}:{prefix}")
        elif _sha256(result_path) != str(receipt.get("result_sha256") or ""):
            blockers.append(f"step_receipt_result_sha256_mismatch:{prefix}")
    step = {
        "step_index": step_index,
        "step_id": step_id,
        "step_type": str(receipt.get("step_type") or ""),
        "status": "completed",
        "receipt_status": "verified" if not blockers else "unverified",
        "result_status": str(result.get("status") or "unknown"),
        "golden_live_acceptance": bool(
            isinstance(result.get("evaluation"), dict)
            and result["evaluation"].get("live_acceptance") is True
        ),
    }
    return step, blockers


def _validate_attempt_lineage(
    *,
    artifact_dir: Path,
    run_receipt: dict[str, Any],
    run_id: str,
    contract_id: str,
    execution_sha256: str,
    mode: str,
    final_status: str,
) -> tuple[str, int, list[str]]:
    blockers: list[str] = []
    references = run_receipt.get("attempts")
    expected_count = _safe_int(run_receipt.get("attempt_count"))
    final_attempt_number = _safe_int(run_receipt.get("final_attempt_number"))
    if not isinstance(references, list) or not references:
        return "missing", 0, ["attempt_lineage_missing"]
    if expected_count is None or expected_count != len(references):
        blockers.append("attempt_count_mismatch")
    if final_attempt_number is None or final_attempt_number != len(references):
        blockers.append("final_attempt_number_mismatch")
        final_attempt_number = len(references)
    previous_sha256: str | None = None
    for expected_number, reference in enumerate(references, start=1):
        prefix = str(expected_number)
        if not isinstance(reference, dict):
            blockers.append(f"attempt_reference_not_mapping:{prefix}")
            continue
        relative = str(reference.get("receipt_path") or "").strip()
        path = (artifact_dir / relative).resolve()
        try:
            path.relative_to(artifact_dir.resolve())
        except ValueError:
            blockers.append(f"attempt_receipt_outside_artifact_dir:{prefix}")
            continue
        if not path.is_file():
            blockers.append(f"attempt_receipt_missing:{prefix}")
            continue
        actual_sha256 = _sha256(path)
        if actual_sha256 != str(reference.get("receipt_sha256") or ""):
            blockers.append(f"attempt_receipt_sha256_mismatch:{prefix}")
        payload, error = _read_mapping(path)
        if error:
            blockers.append(f"attempt_receipt_{error}:{prefix}")
            continue
        expected = {
            "schema_version": 1,
            "producer": _RUN_RECEIPT_PRODUCER,
            "attempt_number": expected_number,
            "attempt_id": f"attempt-{expected_number:03d}",
            "run_id": run_id,
            "contract_id": contract_id,
            "execution_sha256": execution_sha256,
            "mode": mode,
            "previous_attempt_sha256": previous_sha256,
        }
        for key, value in expected.items():
            if payload.get(key) != value:
                blockers.append(f"attempt_receipt_{key}_mismatch:{prefix}")
        if reference.get("status") != payload.get("status"):
            blockers.append(f"attempt_reference_status_mismatch:{prefix}")
        if expected_number < final_attempt_number and payload.get("status") == "running":
            blockers.append(f"prior_attempt_still_running:{prefix}")
        if expected_number == final_attempt_number and payload.get("status") != final_status:
            blockers.append("final_attempt_status_mismatch")
        previous_sha256 = actual_sha256
    return ("verified" if not blockers else "unverified"), len(references), blockers


def inspect_pipeline_run(artifact_dir: str | Path) -> dict[str, Any]:
    """Build a fail-closed, human-readable projection of one contract run.

    The projection treats `summary.json` as a report, not as authority. A run is
    verified only when summary, trace, run receipt, step receipts, result files,
    and the capsule agree on identity and content hashes.
    """

    root = Path(artifact_dir).expanduser().resolve()
    summary_path = root / "summary.json"
    trace_path = root / "trace.jsonl"
    run_receipt_path = root / "run-receipt.json"
    blockers: list[str] = []

    summary, summary_error = _read_mapping(summary_path)
    if summary_error:
        blockers.append(f"summary_{summary_error}")
    events, trace_error = _read_trace(trace_path)
    if trace_error:
        blockers.append(f"trace_{trace_error}")
    started = _last_event(events, "run.started")
    execution = _last_event(events, "run.execution_fingerprint")
    finished = _last_event(events, "run.finished")
    preflight_failed = _last_event(events, "preflight.failed")
    if not started:
        blockers.append("trace_run_started_missing")
    if not execution:
        blockers.append("trace_execution_fingerprint_missing")
    if not finished:
        blockers.append("trace_run_finished_missing")

    run_receipt, receipt_error = _read_mapping(run_receipt_path)
    if receipt_error:
        blockers.append(f"run_receipt_{receipt_error}")

    run_id = str(
        run_receipt.get("run_id")
        or summary.get("run_id")
        or started.get("run_id")
        or root.name
    )
    contract_id = str(
        run_receipt.get("contract_id")
        or summary.get("contract_id")
        or started.get("contract")
        or ""
    )
    execution_sha256 = str(
        run_receipt.get("execution_sha256")
        or summary.get("execution_sha256")
        or execution.get("sha256")
        or ""
    )
    mode = str(run_receipt.get("mode") or summary.get("mode") or started.get("mode") or "unknown")
    reported_status = str(summary.get("status") or "missing")
    derived_status = str(
        finished.get("status")
        or ("failed_preflight" if preflight_failed else "incomplete")
    )

    if run_receipt:
        expected_identity = {
            "schema_version": 2,
            "producer": _RUN_RECEIPT_PRODUCER,
            "run_id": run_id,
            "contract_id": contract_id,
            "execution_sha256": execution_sha256,
            "mode": mode,
            "status": reported_status,
        }
        for key, value in expected_identity.items():
            if run_receipt.get(key) != value:
                blockers.append(f"run_receipt_{key}_mismatch")
        for payload_name, payload, fields in (
            (
                "summary",
                summary,
                ("run_id", "contract_id", "execution_sha256", "mode", "status"),
            ),
            (
                "trace_started",
                started,
                ("run_id",),
            ),
            (
                "trace_finished",
                finished,
                ("run_id", "contract_id", "execution_sha256", "mode", "status"),
            ),
        ):
            aliases = {"contract_id": "contract"} if payload_name == "trace_started" else {}
            for field in fields:
                actual = payload.get(aliases.get(field, field))
                expected = {
                    "run_id": run_id,
                    "contract_id": contract_id,
                    "execution_sha256": execution_sha256,
                    "mode": mode,
                    "status": reported_status,
                }[field]
                if actual != expected:
                    blockers.append(f"{payload_name}_{field}_mismatch")
        if execution.get("sha256") != execution_sha256:
            blockers.append("trace_execution_fingerprint_mismatch")
        _validate_digest(
            artifact_dir=root,
            label="summary",
            reference=run_receipt.get("summary"),
            blockers=blockers,
        )
        _validate_digest(
            artifact_dir=root,
            label="trace",
            reference=run_receipt.get("trace"),
            blockers=blockers,
        )
        _validate_digest(
            artifact_dir=root,
            label="capsule",
            reference=run_receipt.get("capsule"),
            blockers=blockers,
        )
    if reported_status != derived_status:
        blockers.append("summary_trace_status_mismatch")

    attempt_lineage_status = "missing"
    attempt_count = 0
    final_attempt_number = _safe_int(run_receipt.get("final_attempt_number")) or 0
    if run_receipt:
        attempt_lineage_status, attempt_count, attempt_blockers = (
            _validate_attempt_lineage(
                artifact_dir=root,
                run_receipt=run_receipt,
                run_id=run_id,
                contract_id=contract_id,
                execution_sha256=execution_sha256,
                mode=mode,
                final_status=reported_status,
            )
        )
        blockers.extend(attempt_blockers)

    steps: list[dict[str, Any]] = []
    for raw_step in run_receipt.get("steps", []) if isinstance(run_receipt.get("steps"), list) else []:
        if not isinstance(raw_step, dict):
            blockers.append("run_receipt_step_not_mapping")
            continue
        step, step_blockers = _validate_step_receipt(
            artifact_dir=root,
            step_reference=raw_step,
            run_id=run_id,
            contract_id=contract_id,
            execution_sha256=execution_sha256,
            final_attempt_number=final_attempt_number,
        )
        if step:
            steps.append(step)
        blockers.extend(step_blockers)
    if run_receipt:
        expected_step_count = _safe_int(run_receipt.get("step_count"))
        completed_step_count = _safe_int(run_receipt.get("completed_step_count"))
        if expected_step_count is None:
            blockers.append("run_receipt_step_count_invalid")
            expected_step_count = -1
        if completed_step_count is None:
            blockers.append("run_receipt_completed_step_count_invalid")
            completed_step_count = -1
        if completed_step_count != len(steps):
            blockers.append("run_receipt_completed_step_count_mismatch")
        if reported_status == "passed" and completed_step_count != expected_step_count:
            blockers.append("passed_run_missing_step_receipts")

    receipt_trust_status = _receipt_trust_status(run_receipt) if run_receipt else "missing"
    if receipt_trust_status == "hmac_invalid":
        blockers.append("run_receipt_hmac_invalid")
    blockers = list(dict.fromkeys(blockers))
    verification_status = "verified" if not blockers else "unverified"
    acceptance_class = "live" if mode == "live" else "fixture"
    live_blockers: list[str] = []
    if acceptance_class != "live":
        live_blockers.append("fixture_or_dry_run")
    if verification_status != "verified":
        live_blockers.append("run_not_verified")
    if derived_status != "passed":
        live_blockers.append(f"run_status_{derived_status}")
    if acceptance_class == "live":
        if receipt_trust_status != "hmac_verified":
            live_blockers.append(f"run_receipt_{receipt_trust_status}")
        if not any(step.get("golden_live_acceptance") is True for step in steps):
            live_blockers.append("golden_live_acceptance_missing")

    return {
        "schema_version": 1,
        "run_id": run_id,
        "contract_id": contract_id,
        "mode": mode,
        "acceptance_class": acceptance_class,
        "reported_status": reported_status,
        "derived_status": derived_status,
        "verification_status": verification_status,
        "receipt_trust_status": receipt_trust_status,
        "attempt_lineage_status": attempt_lineage_status,
        "attempt_count": attempt_count,
        "live_acceptance_eligible": not live_blockers,
        "blockers": blockers,
        "live_blockers": live_blockers,
        "steps": steps,
        "started_at": str(summary.get("started_at") or started.get("at") or ""),
        "finished_at": str(summary.get("finished_at") or finished.get("at") or ""),
        "evidence": {
            "artifact_dir": str(root),
            "summary_path": str(summary_path),
            "trace_path": str(trace_path),
            "run_receipt_path": str(run_receipt_path),
            "execution_sha256": execution_sha256,
        },
    }


def summarize_pipeline_runs(
    artifacts_root: str | Path,
    *,
    limit: int = 50,
) -> dict[str, Any]:
    root = Path(artifacts_root).expanduser().resolve()
    candidates = {
        path.parent
        for pattern in (
            "*/*/summary.json",
            "*/*/run-receipt.json",
            "*/*/trace.jsonl",
            "*/*/run.sqlite",
        )
        for path in root.glob(pattern)
        if path.is_file()
    }
    ordered = sorted(
        candidates,
        key=lambda path: max(
            (
                item.stat().st_mtime
                for item in (path / "run-receipt.json", path / "summary.json")
                if item.exists()
            ),
            default=0,
        ),
        reverse=True,
    )[: max(0, int(limit))]
    items: list[dict[str, Any]] = []
    for path in ordered:
        try:
            items.append(inspect_pipeline_run(path))
        except Exception as exc:
            items.append(
                {
                    "schema_version": 1,
                    "run_id": path.name,
                    "contract_id": "",
                    "mode": "unknown",
                    "acceptance_class": "unknown",
                    "reported_status": "unreadable",
                    "derived_status": "incomplete",
                    "verification_status": "unverified",
                    "receipt_trust_status": "unreadable",
                    "attempt_lineage_status": "unreadable",
                    "attempt_count": 0,
                    "live_acceptance_eligible": False,
                    "blockers": [f"inspector_error:{type(exc).__name__}"],
                    "live_blockers": ["run_not_verified"],
                    "steps": [],
                    "started_at": "",
                    "finished_at": "",
                    "evidence": {"artifact_dir": str(path)},
                }
            )
    return {
        "schema_version": 1,
        "available": bool(items),
        "counts": {
            "total": len(items),
            "verified": sum(
                item["verification_status"] == "verified" for item in items
            ),
            "unverified": sum(
                item["verification_status"] != "verified" for item in items
            ),
            "live_eligible": sum(
                bool(item["live_acceptance_eligible"]) for item in items
            ),
        },
        "items": items,
    }
