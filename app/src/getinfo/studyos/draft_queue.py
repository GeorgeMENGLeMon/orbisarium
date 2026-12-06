from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


DEFAULT_STUDYOS_VAULT = Path("/Users/mengqingliu/StudyOS")
DEFAULT_DRAFT_RELATIVE = Path("_Inbox") / "GetInformation"


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "getinformation"


def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name)
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def resolve_studyos_draft_root(*, artifact_dir: Path, explicit_root: str | Path | None = None) -> tuple[Path, str]:
    if explicit_root is not None:
        return Path(explicit_root).expanduser().resolve(), "explicit"
    env_draft = _env_path("GETINFO_STUDYOS_DRAFT_ROOT")
    if env_draft is not None:
        return env_draft, "explicit_env"
    vault = _env_path("GETINFO_STUDYOS_VAULT") or DEFAULT_STUDYOS_VAULT
    if vault.exists():
        return (vault / DEFAULT_DRAFT_RELATIVE).resolve(), "studyos_vault"
    return (artifact_dir / "studyos-drafts").resolve(), "artifact_queue"


def _report_rows(conn: sqlite3.Connection, *, run_id: str, product_ids: tuple[str, ...] | None) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    params: list[Any] = [run_id]
    product_filter = ""
    if product_ids:
        product_filter = " AND ro.product_id IN (" + ",".join("?" for _ in product_ids) + ")"
        params.extend(product_ids)
    return conn.execute(
        f"""
        SELECT
          ro.id AS report_output_id,
          ro.run_id,
          ro.product_id,
          ro.title,
          ro.source_event_ids_json,
          ro.target_channels_json,
          ro.raw_json AS report_raw_json,
          a.uri AS markdown_path
        FROM report_outputs ro
        JOIN artifacts a ON a.id = ro.markdown_artifact_id
        WHERE ro.run_id = ?
          AND ro.status = 'rendered'
          {product_filter}
        ORDER BY ro.updated_at DESC, ro.product_id ASC
        """,
        params,
    ).fetchall()


def _frontmatter(
    *,
    run_id: str,
    report_output_id: str,
    product_id: str,
    privacy_scope: str,
    evidence_ids: list[str],
    source_path: str,
) -> str:
    evidence_lines = "\n".join(f"  - {item}" for item in evidence_ids[:80])
    if not evidence_lines:
        evidence_lines = "  - none"
    return "\n".join(
        [
            "---",
            "source: getinformation",
            f"source_run_id: {run_id}",
            f"report_output_id: {report_output_id}",
            f"product_id: {product_id}",
            f"privacy_scope: {privacy_scope}",
            "status: draft_queue",
            f"source_path: {source_path}",
            "evidence_ids:",
            evidence_lines,
            f"created_at: {utc_now()}",
            "---",
            "",
        ]
    )


def _strip_existing_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5 :].lstrip()
    return text


def export_reports_to_studyos(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    product_ids: tuple[str, ...] | None = None,
    draft_root: str | Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    target_root, export_kind = resolve_studyos_draft_root(artifact_dir=artifact_dir, explicit_root=draft_root)
    trace_path = artifact_dir / "studyos-export.jsonl"
    rows = _report_rows(conn, run_id=run_id, product_ids=product_ids)
    exported: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    if not dry_run:
        target_root.mkdir(parents=True, exist_ok=True)
    for row in rows:
        source_path = Path(str(row["markdown_path"]))
        if not source_path.exists():
            skipped.append(
                {
                    "report_output_id": row["report_output_id"],
                    "reason": "missing_markdown_artifact",
                    "source_path": str(source_path),
                }
            )
            continue
        evidence_ids = json.loads(row["source_event_ids_json"] or "[]")
        if not isinstance(evidence_ids, list):
            evidence_ids = []
        report_raw = _loads(row["report_raw_json"])
        file_name = report_raw.get("file_name") or source_path.name
        target_name = f"{run_id}-{row['product_id']}-{_slug(str(file_name))}.md"
        target_path = target_root / target_name
        privacy_scope = "private"
        body = source_path.read_text(encoding="utf-8", errors="replace")
        content = _frontmatter(
            run_id=run_id,
            report_output_id=row["report_output_id"],
            product_id=row["product_id"],
            privacy_scope=privacy_scope,
            evidence_ids=[str(item) for item in evidence_ids],
            source_path=str(source_path),
        ) + _strip_existing_frontmatter(body)
        export_id = f"studyos_export_{_digest(run_id, row['report_output_id'], target_path)}"
        now = utc_now()
        raw_json = {
            "target_channels": json.loads(row["target_channels_json"] or "[]"),
            "export_kind": export_kind,
            "source_report_title": row["title"],
        }
        if not dry_run:
            target_path.write_text(content, encoding="utf-8")
            conn.execute(
                """
                INSERT INTO studyos_exports
                  (id, run_id, report_output_id, product_id, export_kind, status, source_path, target_path,
                   privacy_scope, evidence_ids_json, created_at, updated_at, raw_json)
                VALUES (?, ?, ?, ?, ?, 'exported', ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  status=excluded.status,
                  source_path=excluded.source_path,
                  target_path=excluded.target_path,
                  privacy_scope=excluded.privacy_scope,
                  evidence_ids_json=excluded.evidence_ids_json,
                  updated_at=excluded.updated_at,
                  raw_json=excluded.raw_json
                """,
                (
                    export_id,
                    run_id,
                    row["report_output_id"],
                    row["product_id"],
                    export_kind,
                    str(source_path),
                    str(target_path),
                    privacy_scope,
                    json.dumps(evidence_ids, ensure_ascii=False),
                    now,
                    now,
                    json.dumps(raw_json, ensure_ascii=False, sort_keys=True),
                ),
            )
            conn.commit()
        item = {
            "id": export_id,
            "report_output_id": row["report_output_id"],
            "product_id": row["product_id"],
            "export_kind": export_kind,
            "target_path": str(target_path),
            "source_path": str(source_path),
            "status": "dry_run" if dry_run else "exported",
        }
        append_jsonl(trace_path, {"event": "studyos_export.item", **item, "at": now})
        exported.append(item)
    result = {
        "status": "pass" if rows else "skipped_no_reports",
        "run_id": run_id,
        "export_kind": export_kind,
        "target_root": str(target_root),
        "exported_count": len(exported),
        "skipped_count": len(skipped),
        "exported": exported,
        "skipped": skipped,
    }
    write_json(artifact_dir / "studyos-export-summary.json", result)
    append_jsonl(trace_path, {"event": "studyos_export.completed", **result, "at": utc_now()})
    return result


def studyos_export_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "counts": {}, "items": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM studyos_exports
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            rows = conn.execute(
                """
                SELECT id, run_id, product_id, export_kind, status, target_path, updated_at
                FROM studyos_exports
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "counts": {}, "items": []}
    return {
        "available": True,
        "counts": {row["status"]: row["n"] for row in status_rows},
        "items": [
            {
                "id": row["id"],
                "runId": row["run_id"],
                "productId": row["product_id"],
                "exportKind": row["export_kind"],
                "status": row["status"],
                "targetPath": row["target_path"],
                "updatedAt": row["updated_at"],
            }
            for row in rows
        ],
    }
