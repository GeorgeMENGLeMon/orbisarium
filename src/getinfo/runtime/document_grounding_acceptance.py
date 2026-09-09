from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import read_jsonl, utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _run_dir_candidates(artifact_root: Path, *, run_id: str | None = None) -> list[Path]:
    if not artifact_root.exists():
        return []
    dirs = [path.parent for path in artifact_root.glob("*/*/document-chunks.jsonl")]
    if run_id:
        dirs = [path for path in dirs if path.name == run_id]
    return sorted(dirs, key=lambda path: (path / "document-chunks.jsonl").stat().st_mtime, reverse=True)


def _latest_run_dir(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    candidates = _run_dir_candidates(artifact_root, run_id=run_id)
    return candidates[0] if candidates else None


def _check_trace(run_dir: Path | None) -> dict[str, Any]:
    if run_dir is None:
        return _fail("document_grounding.trace", "no run directory with document-chunks.jsonl was found")
    trace_path = run_dir / "document-grounding.jsonl"
    if not trace_path.exists():
        return _fail("document_grounding.trace", "document-grounding.jsonl is missing", path=str(trace_path))
    rows = read_jsonl(trace_path)
    completed = [row for row in rows if row.get("event") == "document_grounding.completed"]
    ready = [row for row in rows if row.get("event") == "document_grounding.document_ready"]
    if not completed:
        return _fail("document_grounding.trace", "document grounding completion event is missing", path=str(trace_path))
    if completed[-1].get("status") != "pass":
        return _fail(
            "document_grounding.trace",
            "latest document grounding completion status is not pass",
            path=str(trace_path),
            observedStatus=completed[-1].get("status"),
        )
    return _pass("document_grounding.trace", path=str(trace_path), readyCount=len(ready), completedCount=len(completed))


def _check_chunk_artifact(run_dir: Path | None, *, min_chunks: int) -> tuple[dict[str, Any], int]:
    if run_dir is None:
        return _fail("document_grounding.chunk_artifact", "no run directory was found"), 0
    chunks_path = run_dir / "document-chunks.jsonl"
    if not chunks_path.exists():
        return _fail("document_grounding.chunk_artifact", "document-chunks.jsonl is missing", path=str(chunks_path)), 0
    rows = read_jsonl(chunks_path)
    valid_rows = [
        row
        for row in rows
        if row.get("document_id") and row.get("chunk_id") and str(row.get("text") or "").strip()
    ]
    if len(valid_rows) < min_chunks:
        return (
            _fail(
                "document_grounding.chunk_artifact",
                f"valid document chunk rows are below {min_chunks}",
                path=str(chunks_path),
                validChunkRows=len(valid_rows),
            ),
            len(valid_rows),
        )
    return _pass("document_grounding.chunk_artifact", path=str(chunks_path), validChunkRows=len(valid_rows)), len(valid_rows)


def _sqlite_summary(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return {"exists": False, "error": "missing", "documents": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            document_count = conn.execute("SELECT COUNT(*) AS count FROM source_documents").fetchone()["count"]
            chunk_count = conn.execute("SELECT COUNT(*) AS count FROM document_chunks").fetchone()["count"]
            evidence_span_count = conn.execute("SELECT COUNT(*) AS count FROM evidence_spans").fetchone()["count"]
            documents = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, source_url, title, original_path
                    FROM source_documents
                    ORDER BY id
                    """
                ).fetchall()
            ]
    except Exception as exc:
        return {"exists": True, "error": exc.__class__.__name__, "documents": []}
    return {
        "exists": True,
        "documentCount": int(document_count),
        "chunkCount": int(chunk_count),
        "evidenceSpanCount": int(evidence_span_count),
        "documents": documents,
    }


def _check_sqlite(db_path: Path, summary: dict[str, Any], *, min_documents: int, min_chunks: int) -> dict[str, Any]:
    if not summary.get("exists"):
        return _fail("document_grounding.sqlite", "run.sqlite is missing", path=str(db_path))
    if summary.get("error"):
        return _fail("document_grounding.sqlite", f"run.sqlite could not be inspected: {summary['error']}", path=str(db_path))
    failures: list[str] = []
    if int(summary.get("documentCount") or 0) < min_documents:
        failures.append(f"source_documents below {min_documents}")
    if int(summary.get("chunkCount") or 0) < min_chunks:
        failures.append(f"document_chunks below {min_chunks}")
    payload = {
        "path": str(db_path),
        "documentCount": int(summary.get("documentCount") or 0),
        "chunkCount": int(summary.get("chunkCount") or 0),
    }
    if failures:
        return _fail("document_grounding.sqlite", "; ".join(failures), **payload)
    return _pass("document_grounding.sqlite", **payload)


def _check_original_paths(summary: dict[str, Any]) -> dict[str, Any]:
    documents = summary.get("documents") if isinstance(summary.get("documents"), list) else []
    missing: list[str] = []
    empty: list[str] = []
    checked = 0
    for row in documents:
        original_path = str(row.get("original_path") or "").strip()
        if not original_path:
            missing.append(str(row.get("id") or "unknown"))
            continue
        path = Path(original_path)
        if not path.exists():
            missing.append(original_path)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            empty.append(original_path)
            continue
        if not text.strip():
            empty.append(original_path)
            continue
        checked += 1
    if missing or empty:
        reason_parts = []
        if missing:
            reason_parts.append(f"missing original_path: {', '.join(missing[:5])}")
        if empty:
            reason_parts.append(f"empty unreadable original_path: {', '.join(empty[:5])}")
        return _fail("document_grounding.original_paths", "; ".join(reason_parts), checkedOriginalPaths=checked)
    if not documents:
        return _fail("document_grounding.original_paths", "no source_documents were found")
    return _pass("document_grounding.original_paths", checkedOriginalPaths=checked)


def _check_evidence_spans(summary: dict[str, Any], *, min_evidence_spans: int) -> dict[str, Any]:
    count = int(summary.get("evidenceSpanCount") or 0)
    if count < min_evidence_spans:
        return _fail(
            "document_grounding.evidence_spans",
            f"evidence_spans below {min_evidence_spans}",
            evidenceSpanCount=count,
        )
    return _pass("document_grounding.evidence_spans", evidenceSpanCount=count)


def run_document_grounding_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_documents: int = 1,
    min_chunks: int = 1,
    min_evidence_spans: int = 1,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    run_dir = _latest_run_dir(profile.paths["artifacts"], run_id=run_id)
    db_path = run_dir / "run.sqlite" if run_dir else Path("run.sqlite")
    summary = _sqlite_summary(db_path)
    chunk_check, chunk_artifact_count = _check_chunk_artifact(run_dir, min_chunks=min_chunks)
    checks = [
        _check_trace(run_dir),
        chunk_check,
        _check_sqlite(db_path, summary, min_documents=min_documents, min_chunks=min_chunks),
        _check_original_paths(summary),
        _check_evidence_spans(summary, min_evidence_spans=min_evidence_spans),
    ]
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"document-grounding-acceptance-{_artifact_stamp(created_at)}.json"
    )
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
            "documentCount": int(summary.get("documentCount") or 0),
            "chunkCount": int(summary.get("chunkCount") or 0),
            "chunkArtifactRowCount": chunk_artifact_count,
            "evidenceSpanCount": int(summary.get("evidenceSpanCount") or 0),
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
