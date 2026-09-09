from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.investigation.loop import (
    InvestigationReceipt,
    load_verified_investigation_journal,
)
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import read_jsonl, utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": exc.__class__.__name__, "_path": str(path)}
    return payload if isinstance(payload, dict) else {"_load_error": "not_object", "_path": str(path)}


def _deep_research_traces(artifact_root: Path) -> list[Path]:
    return sorted(artifact_root.glob("*/*/deep-research-trace.json"), key=lambda path: path.stat().st_mtime, reverse=True)


def _latest_deep_research_trace(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    traces = _deep_research_traces(artifact_root)
    if run_id:
        traces = [path for path in traces if path.parent.name == run_id]
    if not traces:
        return None
    return traces[0]


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _typed_investigation_receipts(trace: dict[str, Any]) -> list[dict[str, Any]]:
    receipts = trace.get("investigation_receipts")
    return [item for item in receipts if isinstance(item, dict)] if isinstance(receipts, list) else []


def _integrity_key(env: Mapping[str, str] | None) -> tuple[bytes | None, str | None]:
    runtime_env = dict(os.environ)
    runtime_env.update(env or {})
    raw = str(runtime_env.get("GETINFO_HARNESS_INTEGRITY_KEY") or "").strip()
    if not raw:
        return None, "GETINFO_HARNESS_INTEGRITY_KEY is missing"
    try:
        candidate = bytes.fromhex(raw)
    except ValueError:
        candidate = raw.encode("utf-8")
    if len(candidate) < 32:
        candidate = hashlib.sha256(candidate).digest()
    return candidate, None


def _verified_receipts(
    payloads: list[dict[str, Any]],
    *,
    run_dir: Path,
    integrity_key: bytes | None,
    key_error: str | None,
) -> tuple[list[InvestigationReceipt], list[str]]:
    if key_error or integrity_key is None:
        return [], [key_error or "integrity key is unavailable"]
    verified: list[InvestigationReceipt] = []
    failures: list[str] = []
    run_root = run_dir.resolve()
    for index, payload in enumerate(payloads):
        try:
            receipt = InvestigationReceipt.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            failures.append(f"receipt[{index}] typed deserialization failed: {exc}")
            continue
        if not receipt.verify_hmac(integrity_key):
            failures.append(f"receipt[{index}] HMAC mismatch")
            continue
        journal_path = Path(receipt.journal_path).expanduser().resolve()
        if not journal_path.is_relative_to(run_root):
            failures.append(f"receipt[{index}] journal path escapes the run artifact directory")
            continue
        try:
            journal_receipt = load_verified_investigation_journal(
                journal_path,
                integrity_key=integrity_key,
            )
        except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
            failures.append(f"receipt[{index}] journal/HMAC validation failed: {exc}")
            continue
        if journal_receipt.to_dict() != receipt.to_dict():
            failures.append(f"receipt[{index}] differs from its verified journal receipt")
            continue
        verified.append(receipt)
    return verified, failures


def _check_trace(
    trace: dict[str, Any],
    *,
    trace_path: Path | None,
    verified_receipts: list[InvestigationReceipt],
    receipt_failures: list[str],
    min_rounds: int,
    min_inserted_events: int,
    min_completed_tasks: int,
) -> dict[str, Any]:
    if trace_path is None:
        return _fail("deep_research.trace", "no deep-research-trace.json artifact was found")
    if trace.get("_load_error"):
        return _fail(
            "deep_research.trace",
            f"trace could not be loaded: {trace['_load_error']}",
            path=str(trace_path),
        )
    failures: list[str] = []
    if trace.get("status") not in {"pass", "partial"}:
        failures.append("status is not pass or partial")
    if trace.get("loop_type") != "multi_round_search_critique_synthesis":
        failures.append("loop_type is not multi_round_search_critique_synthesis")
    if trace.get("typed_loop_type") != "evidence_gain_investigation":
        failures.append("typed investigation receipt mode is missing")
    receipts = _typed_investigation_receipts(trace)
    if not receipts:
        failures.append("no typed investigation receipt was found")
    failures.extend(receipt_failures)
    validated_receipts = [
        receipt
        for receipt in verified_receipts
        if receipt.status in {"completed_validated", "completed_with_gaps"}
    ]
    typed_round_count = sum(len(receipt.round_receipts) for receipt in validated_receipts)
    if typed_round_count < min_rounds:
        failures.append(f"typed round receipt count is below {min_rounds}")
    if int(trace.get("inserted_event_count") or 0) < min_inserted_events:
        failures.append(f"inserted_event_count is below {min_inserted_events}")
    if len(validated_receipts) < min_completed_tasks:
        failures.append(f"validated receipt count is below {min_completed_tasks}")
    payload = {
        "path": str(trace_path),
        "runId": trace.get("run_id"),
        "roundCount": typed_round_count,
        "insertedEventCount": int(trace.get("inserted_event_count") or 0),
        "completedTaskCount": sum(item.completed_task_count for item in validated_receipts),
        "validatedReceiptCount": len(validated_receipts),
        "invalidTypedReceiptCount": len(receipts) - len(verified_receipts),
        "nonValidatedReceiptCount": len(verified_receipts) - len(validated_receipts),
    }
    if failures:
        return _fail("deep_research.trace", "; ".join(failures), **payload)
    return _pass("deep_research.trace", **payload)


def _check_round_trace(run_dir: Path) -> dict[str, Any]:
    trace_path = run_dir / "exploration-loop.jsonl"
    rows = read_jsonl(trace_path)
    round_rows = [row for row in rows if row.get("event") == "exploration_round.completed"]
    completed_rows = [row for row in rows if row.get("event") == "exploration_loop.completed"]
    followed_up = any(
        isinstance(row.get("critique"), dict) and row["critique"].get("follow_up_queries")
        for row in round_rows
    )
    converged = any(
        isinstance(row.get("critique"), dict) and row["critique"].get("converged") is True
        for row in round_rows
    )
    if not trace_path.exists():
        return _fail("deep_research.round_trace", "exploration-loop.jsonl is missing", path=str(trace_path))
    if not round_rows:
        return _fail("deep_research.round_trace", "no completed exploration rounds were recorded", path=str(trace_path))
    if not completed_rows:
        return _fail("deep_research.round_trace", "loop completion event is missing", path=str(trace_path))
    typed_rows = [row for row in round_rows if isinstance(row.get("investigation_round_receipt"), dict)]
    if len(typed_rows) != len(round_rows):
        return _fail(
            "deep_research.round_trace",
            "one or more rounds are missing typed investigation receipts",
            path=str(trace_path),
            roundCount=len(round_rows),
        )
    return _pass(
        "deep_research.round_trace",
        path=str(trace_path),
        roundCount=len(round_rows),
        followedUp=followed_up,
        converged=converged,
    )


def _sqlite_summary(
    db_path: Path,
    *,
    run_dir: Path,
    integrity_key: bytes | None,
    key_error: str | None,
) -> dict[str, Any]:
    if not db_path.exists():
        return {"exists": False, "error": "missing"}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            completed_runs = conn.execute(
                "SELECT COUNT(*) AS count FROM exploration_runs WHERE status = 'completed'"
            ).fetchone()["count"]
            completed_tasks = conn.execute(
                "SELECT COUNT(*) AS count FROM exploration_tasks WHERE status = 'completed'"
            ).fetchone()["count"]
            synthesis_rows = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM normalized_events
                WHERE canonical_url LIKE 'getinfo://exploration-synthesis/%'
                   OR normalized_json LIKE '%deep_research_synthesis%'
                """
            ).fetchone()["count"]
            generated_children = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM exploration_tasks
                WHERE task_json LIKE '%exploration_synthesis%'
                   OR task_json LIKE '%parent_task_id%'
                """
            ).fetchone()["count"]
            run_rows = conn.execute("SELECT raw_json FROM exploration_runs").fetchall()
    except Exception as exc:
        return {"exists": True, "error": exc.__class__.__name__}
    typed_receipts: list[dict[str, Any]] = []
    for row in run_rows:
        try:
            raw = json.loads(row["raw_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        receipt = raw.get("investigation_receipt") if isinstance(raw, dict) else None
        if isinstance(receipt, dict):
            typed_receipts.append(receipt)
    verified, receipt_failures = _verified_receipts(
        typed_receipts,
        run_dir=run_dir,
        integrity_key=integrity_key,
        key_error=key_error,
    )
    validated = [
        receipt
        for receipt in verified
        if receipt.status in {"completed_validated", "completed_with_gaps"}
    ]
    return {
        "exists": True,
        "completedRuns": int(completed_runs),
        "completedTasks": int(completed_tasks),
        "synthesisCount": int(synthesis_rows),
        "generatedChildTaskCount": int(generated_children),
        "typedReceiptCount": len(typed_receipts),
        "validatedRuns": len(validated),
        "invalidTypedReceiptCount": len(typed_receipts) - len(verified),
        "nonValidatedReceiptCount": len(verified) - len(validated),
        "receiptFailures": receipt_failures,
        "validatedSynthesisCount": sum(
            1
            for receipt in validated
            if receipt.synthesis_receipt is not None and receipt.synthesis_receipt.successful
        ),
    }


def _check_sqlite(db_path: Path, summary: dict[str, Any], *, min_completed_tasks: int) -> dict[str, Any]:
    if not summary.get("exists"):
        return _fail("deep_research.sqlite", "run.sqlite is missing", path=str(db_path))
    if summary.get("error"):
        return _fail("deep_research.sqlite", f"run.sqlite could not be inspected: {summary['error']}", path=str(db_path))
    if int(summary.get("invalidTypedReceiptCount") or 0) > 0:
        return _fail(
            "deep_research.sqlite",
            "; ".join(str(item) for item in summary.get("receiptFailures", ()))
            or "one or more SQLite receipts failed typed journal/HMAC validation",
            path=str(db_path),
            completedRuns=summary.get("completedRuns"),
            validatedRuns=summary.get("validatedRuns"),
            invalidTypedReceiptCount=summary.get("invalidTypedReceiptCount"),
        )
    if int(summary.get("validatedRuns") or 0) < min_completed_tasks:
        return _fail(
            "deep_research.sqlite",
            f"validated typed exploration runs are below {min_completed_tasks}",
            path=str(db_path),
            completedRuns=summary.get("completedRuns"),
            validatedRuns=summary.get("validatedRuns"),
        )
    return _pass(
        "deep_research.sqlite",
        path=str(db_path),
        completedRuns=summary.get("completedRuns"),
        completedTasks=summary.get("completedTasks"),
        validatedRuns=summary.get("validatedRuns"),
    )


def _check_synthesis(summary: dict[str, Any]) -> dict[str, Any]:
    count = int(summary.get("synthesisCount") or 0)
    validated = int(summary.get("validatedSynthesisCount") or 0)
    if count < 1 or validated < 1:
        return _fail(
            "deep_research.synthesis",
            "no normalized synthesis with a successful governed synthesis receipt was found",
            synthesisCount=count,
            validatedSynthesisCount=validated,
        )
    return _pass(
        "deep_research.synthesis",
        synthesisCount=count,
        validatedSynthesisCount=validated,
    )


def _check_continuation(
    trace: dict[str, Any],
    summary: dict[str, Any],
    validated_receipts: list[InvestigationReceipt],
) -> dict[str, Any]:
    generated = int(trace.get("generated_task_count") or 0)
    persisted = int(summary.get("generatedChildTaskCount") or 0)
    if generated < 1 and persisted < 1:
        if validated_receipts and all(
            not receipt.unresolved_gaps for receipt in validated_receipts
        ):
            return _pass(
                "deep_research.continuation",
                generatedTaskCount=0,
                persistedChildTaskCount=0,
                reason="validated convergence left no unresolved exploration gap",
            )
        return _fail("deep_research.continuation", "no generated follow-up task or validated convergence was recorded")
    return _pass("deep_research.continuation", generatedTaskCount=generated, persistedChildTaskCount=persisted)


def run_deep_research_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_rounds: int = 1,
    min_inserted_events: int = 0,
    min_completed_tasks: int = 1,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    trace_path = _latest_deep_research_trace(profile.paths["artifacts"], run_id=run_id)
    run_dir = trace_path.parent if trace_path else None
    trace = _load_json(trace_path) if trace_path else {}
    integrity_key, key_error = _integrity_key(env)
    trace_receipts, trace_receipt_failures = (
        _verified_receipts(
            _typed_investigation_receipts(trace),
            run_dir=run_dir,
            integrity_key=integrity_key,
            key_error=key_error,
        )
        if run_dir
        else ([], ["no run artifact directory was found"])
    )
    sqlite_summary = (
        _sqlite_summary(
            run_dir / "run.sqlite",
            run_dir=run_dir,
            integrity_key=integrity_key,
            key_error=key_error,
        )
        if run_dir
        else {"exists": False, "error": "missing"}
    )
    checks = [
        _check_trace(
            trace,
            trace_path=trace_path,
            verified_receipts=trace_receipts,
            receipt_failures=trace_receipt_failures,
            min_rounds=min_rounds,
            min_inserted_events=min_inserted_events,
            min_completed_tasks=min_completed_tasks,
        )
    ]
    if run_dir:
        checks.append(_check_round_trace(run_dir))
    else:
        checks.append(_fail("deep_research.round_trace", "no run artifact directory was found"))
    checks.append(_check_sqlite(run_dir / "run.sqlite" if run_dir else Path("run.sqlite"), sqlite_summary, min_completed_tasks=min_completed_tasks))
    checks.append(_check_synthesis(sqlite_summary))
    validated_trace_receipts = [
        receipt
        for receipt in trace_receipts
        if receipt.status in {"completed_validated", "completed_with_gaps"}
    ]
    checks.append(
        _check_continuation(trace, sqlite_summary, validated_trace_receipts)
    )
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"deep-research-acceptance-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "requestedRunId": run_id,
        "runArtifactDir": str(run_dir) if run_dir else "",
        "checks": checks,
        "summary": {
            "runId": trace.get("run_id"),
            "roundCount": int(trace.get("round_count") or 0),
            "insertedEventCount": int(trace.get("inserted_event_count") or 0),
            "completedTaskCount": int(trace.get("completed") or 0),
            "validatedReceiptCount": sum(
                receipt.completed_task_count for receipt in validated_trace_receipts
            ),
            "synthesisCount": int(sqlite_summary.get("synthesisCount") or 0),
            "generatedTaskCount": int(trace.get("generated_task_count") or 0),
            "persistedChildTaskCount": int(sqlite_summary.get("generatedChildTaskCount") or 0),
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
