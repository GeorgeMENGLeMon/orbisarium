from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.dossiers.rendering import (
    render_dossier_html,
    render_dossier_markdown,
)
from getinfo.dossiers.topic_sync import dossier_snapshot_quality_blockers
from getinfo.utils import append_jsonl, file_integrity_receipt, utc_now, write_json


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


def _load_json_value(raw: Any, default: Any) -> Any:
    if raw in (None, ""):
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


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
          a.uri AS markdown_path,
          a.content_sha256 AS markdown_sha256,
          a.size_bytes AS markdown_size_bytes
        FROM report_outputs ro
        JOIN artifacts a ON a.id = ro.markdown_artifact_id
        WHERE ro.run_id = ?
          AND ro.status = 'rendered'
          {product_filter}
        ORDER BY ro.updated_at DESC, ro.product_id ASC
        """,
        params,
    ).fetchall()


def _artifact_integrity_error(
    path: Path,
    *,
    expected_sha256: Any,
    expected_size_bytes: Any,
) -> str | None:
    digest = str(expected_sha256 or "").strip().lower()
    try:
        size_bytes = int(expected_size_bytes)
    except (TypeError, ValueError):
        return "missing_artifact_integrity_metadata"
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or size_bytes < 0:
        return "missing_artifact_integrity_metadata"
    payload = path.read_bytes()
    if len(payload) != size_bytes:
        return "artifact_size_mismatch"
    if hashlib.sha256(payload).hexdigest() != digest:
        return "artifact_hash_mismatch"
    return None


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


def _export_status(
    *,
    candidate_count: int,
    exported_count: int,
    skipped_count: int,
    empty_status: str,
) -> str:
    if candidate_count == 0:
        return empty_status
    if exported_count == 0:
        return "blocked"
    if skipped_count > 0:
        return "partial"
    return "pass"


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
        integrity_error = _artifact_integrity_error(
            source_path,
            expected_sha256=row["markdown_sha256"],
            expected_size_bytes=row["markdown_size_bytes"],
        )
        if integrity_error:
            skipped.append(
                {
                    "report_output_id": row["report_output_id"],
                    "reason": integrity_error,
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
    output_files = (
        [file_integrity_receipt(item["target_path"]) for item in exported]
        if not dry_run
        else []
    )
    result = {
        "status": _export_status(
            candidate_count=len(rows),
            exported_count=len(exported),
            skipped_count=len(skipped),
            empty_status="skipped_no_reports",
        ),
        "run_id": run_id,
        "export_kind": export_kind,
        "target_root": str(target_root),
        "exported_count": len(exported),
        "skipped_count": len(skipped),
        "exported": exported,
        "skipped": skipped,
        "output_files": output_files,
        "output_file_count": len(output_files),
    }
    write_json(artifact_dir / "studyos-export-summary.json", result)
    append_jsonl(trace_path, {"event": "studyos_export.completed", **result, "at": utc_now()})
    return result


def _dossier_snapshot_rows(
    conn: sqlite3.Connection,
    *,
    dossier_ids: tuple[str, ...] | None,
    limit: int,
) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    params: list[Any] = []
    dossier_filter = ""
    if dossier_ids:
        dossier_filter = (
            " AND d.id IN (" + ",".join("?" for _ in dossier_ids) + ")"
        )
        params.extend(dossier_ids)
    params.append(max(1, int(limit)))
    return conn.execute(
        f"""
        SELECT
          d.id AS dossier_id,
          d.slug,
          d.title,
          d.primary_topic_id,
          d.privacy_scope,
          d.raw_json AS dossier_raw_json,
          ds.id AS snapshot_id,
          ds.dossier_version,
          ds.snapshot_json,
          ds.content_sha256 AS snapshot_sha256,
          ds.created_at AS snapshot_created_at
        FROM research_dossiers d
        JOIN dossier_snapshots ds
          ON ds.id = (
            SELECT latest.id
            FROM dossier_snapshots latest
            WHERE latest.dossier_id=d.id
            ORDER BY latest.dossier_version DESC, latest.created_at DESC
            LIMIT 1
          )
        WHERE d.status <> 'superseded'
          {dossier_filter}
        ORDER BY
          CASE d.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
          d.updated_at DESC,
          d.id
        LIMIT ?
        """,
        params,
    ).fetchall()


def _snapshot_analysis_run_id(
    snapshot: dict[str, Any],
    *,
    dossier_raw_json: Any,
) -> str:
    dossier = snapshot.get("dossier")
    dossier = dossier if isinstance(dossier, dict) else {}
    snapshot_raw = dossier.get("raw")
    snapshot_raw = snapshot_raw if isinstance(snapshot_raw, dict) else {}
    database_raw = _loads(str(dossier_raw_json or ""))
    return str(
        snapshot_raw.get("source_analysis_run_id")
        or database_raw.get("source_analysis_run_id")
        or ""
    ).strip()


def _analysis_run_is_current_and_accepted(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    analysis_run_id: str,
    topic_id: str,
) -> bool:
    rows = conn.execute(
        """
        SELECT ar.status AS analysis_status, aa.status AS artifact_status,
               aa.quality_json
        FROM analysis_runs ar
        JOIN analysis_artifacts aa ON aa.analysis_run_id=ar.id
        WHERE ar.id=? AND ar.run_id=? AND aa.run_id=ar.run_id AND aa.topic_id=?
        ORDER BY aa.updated_at DESC, aa.id ASC
        """,
        (analysis_run_id, run_id, topic_id),
    ).fetchall()
    accepted = {"accepted", "completed", "completed_validated", "pass", "passed"}
    for row in rows:
        quality = _loads(row["quality_json"])
        blockers = quality.get("blockers")
        blockers = blockers if isinstance(blockers, list) else []
        if (
            str(row["analysis_status"] or "").lower() in accepted
            and str(row["artifact_status"] or "").lower() in accepted
            and str(quality.get("status") or "").lower() in accepted
            and not [item for item in blockers if str(item).strip()]
        ):
            return True
    return False


def _linked_atlas(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
) -> dict[str, Any] | None:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
          a.id AS atlas_id,
          a.focal_paper_id,
          a.privacy_scope,
          a.created_at,
          v.id AS version_id,
          v.version,
          v.payload_sha256 AS content_hash,
          v.created_at AS version_created_at
        FROM paper_atlases a
        LEFT JOIN paper_atlas_versions v
          ON v.id = (
            SELECT latest.id
            FROM paper_atlas_versions latest
            WHERE latest.atlas_id=a.id
            ORDER BY latest.version DESC, latest.created_at DESC
            LIMIT 1
          )
        WHERE a.dossier_id=?
        ORDER BY a.created_at DESC, a.id
        LIMIT 1
        """,
        (dossier_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _linked_experiments(
    conn: sqlite3.Connection,
    *,
    topic_id: str | None,
    run_id: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    if not topic_id:
        return []
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT *
        FROM experiment_runs
        WHERE topic_id=? AND run_id=?
        ORDER BY started_at DESC, id
        LIMIT ?
        """,
        (topic_id, run_id, max(1, int(limit))),
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["plan_json"] = _load_json_value(item.get("plan_json"), {})
        item["raw_json"] = _load_json_value(item.get("raw_json"), {})
        evaluation = conn.execute(
            """
            SELECT id, status, metric_json, finding, raw_json, created_at
            FROM result_evaluations
            WHERE experiment_run_id=?
            ORDER BY created_at DESC, id
            LIMIT 1
            """,
            (item["id"],),
        ).fetchone()
        decision = conn.execute(
            """
            SELECT id, decision_type, status, metric_json, rationale,
                   proposal_uri, raw_json, created_at, updated_at
            FROM experiment_decisions
            WHERE experiment_run_id=?
            ORDER BY updated_at DESC, id
            LIMIT 1
            """,
            (item["id"],),
        ).fetchone()
        item["evaluation"] = (
            {
                **dict(evaluation),
                "metric_json": _load_json_value(evaluation["metric_json"], {}),
                "raw_json": _load_json_value(evaluation["raw_json"], {}),
            }
            if evaluation is not None
            else None
        )
        item["decision"] = (
            {
                **dict(decision),
                "metric_json": _load_json_value(decision["metric_json"], {}),
                "raw_json": _load_json_value(decision["raw_json"], {}),
            }
            if decision is not None
            else None
        )
        items.append(item)
    return items


def _has_validated_experiment(items: list[dict[str, Any]]) -> bool:
    accepted_run_statuses = {
        "completed",
        "completed_validated",
        "executed_passed",
        "measured",
        "pass",
        "passed",
    }
    accepted_evaluation_statuses = {
        "accepted",
        "completed",
        "completed_validated",
        "pass",
        "passed",
    }
    rejected_decision_statuses = {"", "blocked", "failed", "rejected"}
    for item in items:
        evaluation = item.get("evaluation")
        decision = item.get("decision")
        if not isinstance(evaluation, dict) or not isinstance(decision, dict):
            continue
        if str(item.get("status") or "").lower() not in accepted_run_statuses:
            continue
        if (
            str(evaluation.get("status") or "").lower()
            not in accepted_evaluation_statuses
        ):
            continue
        if str(decision.get("status") or "").lower() in rejected_decision_statuses:
            continue
        return True
    return False


def _dossier_frontmatter(
    *,
    run_id: str,
    analysis_run_id: str,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    topic_id: str | None,
    privacy_scope: str,
    evidence_ids: list[str],
    source_path: str,
) -> str:
    evidence_lines = "\n".join(f"  - {item}" for item in evidence_ids[:160])
    if not evidence_lines:
        evidence_lines = "  - none"
    return "\n".join(
        [
            "---",
            "source: getinformation",
            "product_id: dossier_research_note",
            f"source_run_id: {run_id}",
            f"source_analysis_run_id: {analysis_run_id}",
            f"dossier_id: {dossier_id}",
            f"snapshot_id: {snapshot_id}",
            f"snapshot_sha256: {snapshot_sha256}",
            f"topic_id: {topic_id or 'none'}",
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


def export_dossiers_to_studyos(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    dossier_ids: tuple[str, ...] | None = None,
    draft_root: str | Path | None = None,
    limit: int = 8,
    dry_run: bool = False,
) -> dict[str, Any]:
    target_root, root_kind = resolve_studyos_draft_root(
        artifact_dir=artifact_dir,
        explicit_root=draft_root,
    )
    target_root = target_root / "Dossiers"
    rendered_root = artifact_dir / "dossiers"
    trace_path = artifact_dir / "studyos-dossier-export.jsonl"
    rows = _dossier_snapshot_rows(
        conn,
        dossier_ids=dossier_ids,
        limit=limit,
    )
    exported: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    if not dry_run:
        target_root.mkdir(parents=True, exist_ok=True)
        rendered_root.mkdir(parents=True, exist_ok=True)
    for row in rows:
        snapshot = _load_json_value(row["snapshot_json"], {})
        if not isinstance(snapshot, dict):
            skipped.append(
                {
                    "dossier_id": row["dossier_id"],
                    "reason": "invalid_snapshot_json",
                }
            )
            continue
        canonical = json.dumps(
            snapshot,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        actual_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if actual_sha256 != str(row["snapshot_sha256"]):
            skipped.append(
                {
                    "dossier_id": row["dossier_id"],
                    "reason": "snapshot_hash_mismatch",
                }
            )
            continue
        topic_id = str(row["primary_topic_id"] or "").strip()
        analysis_run_id = _snapshot_analysis_run_id(
            snapshot,
            dossier_raw_json=row["dossier_raw_json"],
        )
        if not analysis_run_id:
            skipped.append(
                {
                    "dossier_id": row["dossier_id"],
                    "reason": "analysis_run_binding_missing",
                }
            )
            continue
        if not topic_id or not _analysis_run_is_current_and_accepted(
            conn,
            run_id=run_id,
            analysis_run_id=analysis_run_id,
            topic_id=topic_id,
        ):
            skipped.append(
                {
                    "dossier_id": row["dossier_id"],
                    "reason": "analysis_run_not_current",
                    "analysis_run_id": analysis_run_id,
                    "topic_id": topic_id or None,
                }
            )
            continue
        experiments = _linked_experiments(
            conn,
            topic_id=topic_id or None,
            run_id=run_id,
        )
        semantic_blockers = dossier_snapshot_quality_blockers(
            snapshot,
            analysis_run_id=analysis_run_id,
            validated_experiment_available=_has_validated_experiment(experiments),
        )
        if semantic_blockers:
            skipped.append(
                {
                    "dossier_id": row["dossier_id"],
                    "reason": "dossier_semantic_quality_gate_failed",
                    "analysis_run_id": analysis_run_id,
                    "blockers": semantic_blockers,
                }
            )
            continue
        atlas = _linked_atlas(conn, dossier_id=str(row["dossier_id"]))
        markdown = render_dossier_markdown(
            snapshot,
            atlas=atlas,
            experiments=experiments,
        )
        html_text = render_dossier_html(
            snapshot,
            atlas=atlas,
            experiments=experiments,
        )
        slug = _slug(str(row["slug"] or row["title"] or row["dossier_id"]))
        version_tag = actual_sha256[:12]
        markdown_path = rendered_root / f"{slug}-{version_tag}.md"
        html_path = rendered_root / f"{slug}-{version_tag}.html"
        target_path = target_root / f"{slug}.md"
        evidence = snapshot.get("evidence")
        evidence_ids = [
            str(item.get("evidence_id"))
            for item in evidence
            if isinstance(item, dict) and item.get("evidence_id")
        ] if isinstance(evidence, list) else []
        report_output_id = f"dossier_output_{_digest(row['dossier_id'], actual_sha256)}"
        markdown_artifact_id = (
            f"dossier_markdown_{_digest(row['dossier_id'], actual_sha256)}"
        )
        html_artifact_id = (
            f"dossier_html_{_digest(row['dossier_id'], actual_sha256)}"
        )
        export_id = f"studyos_dossier_{_digest(row['dossier_id'], actual_sha256, target_path)}"
        now = utc_now()
        target_content = _dossier_frontmatter(
            run_id=run_id,
            analysis_run_id=analysis_run_id,
            dossier_id=str(row["dossier_id"]),
            snapshot_id=str(row["snapshot_id"]),
            snapshot_sha256=actual_sha256,
            topic_id=str(row["primary_topic_id"] or "") or None,
            privacy_scope=str(row["privacy_scope"] or "private"),
            evidence_ids=evidence_ids,
            source_path=str(markdown_path),
        ) + markdown
        if not dry_run:
            markdown_path.write_text(markdown, encoding="utf-8")
            html_path.write_text(html_text, encoding="utf-8")
            target_path.write_text(target_content, encoding="utf-8")
            artifact_rows = (
                (
                    markdown_artifact_id,
                    "dossier_research_markdown",
                    str(markdown_path),
                    hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
                    "text/markdown",
                    len(markdown.encode("utf-8")),
                ),
                (
                    html_artifact_id,
                    "dossier_research_html",
                    str(html_path),
                    hashlib.sha256(html_text.encode("utf-8")).hexdigest(),
                    "text/html",
                    len(html_text.encode("utf-8")),
                ),
            )
            for (
                artifact_id,
                artifact_type,
                uri,
                content_sha256,
                media_type,
                size_bytes,
            ) in artifact_rows:
                conn.execute(
                    """
                    INSERT INTO artifacts
                      (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
                       media_type, size_bytes, created_at, raw_json)
                    VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      run_id=excluded.run_id,
                      artifact_type=excluded.artifact_type,
                      uri=excluded.uri,
                      content_sha256=excluded.content_sha256,
                      media_type=excluded.media_type,
                      size_bytes=excluded.size_bytes,
                      raw_json=excluded.raw_json
                    """,
                    (
                        artifact_id,
                        run_id,
                        artifact_type,
                        uri,
                        content_sha256,
                        media_type,
                        size_bytes,
                        now,
                        json.dumps(
                            {
                                "dossier_id": row["dossier_id"],
                                "snapshot_id": row["snapshot_id"],
                                "snapshot_sha256": actual_sha256,
                            },
                            sort_keys=True,
                        ),
                    ),
                )
            report_raw = {
                "dossier_id": row["dossier_id"],
                "dossier_ids": [row["dossier_id"]],
                "topic_ids": (
                    [row["primary_topic_id"]]
                    if row["primary_topic_id"]
                    else []
                ),
                "snapshot_id": row["snapshot_id"],
                "snapshot_sha256": actual_sha256,
                "analysis_run_id": analysis_run_id,
                "file_name": markdown_path.name,
            }
            conn.execute(
                """
                INSERT INTO report_outputs
                  (id, run_id, product_id, title, status, markdown_artifact_id,
                   html_artifact_id, source_event_ids_json, target_channels_json,
                   quality_report_id, created_at, updated_at, raw_json)
                VALUES (?, ?, 'dossier_research_note', ?, 'rendered', ?, ?, ?,
                        '["studyos_export","webui"]', NULL, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  run_id=excluded.run_id,
                  title=excluded.title,
                  status=excluded.status,
                  markdown_artifact_id=excluded.markdown_artifact_id,
                  html_artifact_id=excluded.html_artifact_id,
                  source_event_ids_json=excluded.source_event_ids_json,
                  target_channels_json=excluded.target_channels_json,
                  updated_at=excluded.updated_at,
                  raw_json=excluded.raw_json
                """,
                (
                    report_output_id,
                    run_id,
                    row["title"],
                    markdown_artifact_id,
                    html_artifact_id,
                    json.dumps(evidence_ids, ensure_ascii=False),
                    now,
                    now,
                    json.dumps(report_raw, ensure_ascii=False, sort_keys=True),
                ),
            )
            conn.execute(
                """
                INSERT INTO studyos_exports
                  (id, run_id, report_output_id, product_id, export_kind, status,
                   source_path, target_path, privacy_scope, evidence_ids_json,
                   created_at, updated_at, raw_json)
                VALUES (?, ?, ?, 'dossier_research_note', ?, 'exported', ?, ?, ?,
                        ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  run_id=excluded.run_id,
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
                    report_output_id,
                    f"{root_kind}_dossier",
                    str(markdown_path),
                    str(target_path),
                    str(row["privacy_scope"] or "private"),
                    json.dumps(evidence_ids, ensure_ascii=False),
                    now,
                    now,
                    json.dumps(
                        {
                            "dossier_id": row["dossier_id"],
                            "snapshot_id": row["snapshot_id"],
                            "snapshot_sha256": actual_sha256,
                            "analysis_run_id": analysis_run_id,
                            "html_path": str(html_path),
                        },
                        sort_keys=True,
                    ),
                ),
            )
            conn.commit()
        item = {
            "id": export_id,
            "dossier_id": row["dossier_id"],
            "snapshot_id": row["snapshot_id"],
            "snapshot_sha256": actual_sha256,
            "analysis_run_id": analysis_run_id,
            "report_output_id": report_output_id,
            "target_path": str(target_path),
            "markdown_path": str(markdown_path),
            "html_path": str(html_path),
            "status": "dry_run" if dry_run else "exported",
        }
        append_jsonl(
            trace_path,
            {"event": "studyos_dossier_export.item", **item, "at": now},
        )
        exported.append(item)
    output_files = (
        [
            file_integrity_receipt(path)
            for item in exported
            for path in (
                item["target_path"],
                item["markdown_path"],
                item["html_path"],
            )
        ]
        if not dry_run
        else []
    )
    result = {
        "status": _export_status(
            candidate_count=len(rows),
            exported_count=len(exported),
            skipped_count=len(skipped),
            empty_status="skipped_no_dossier_snapshots",
        ),
        "run_id": run_id,
        "target_root": str(target_root),
        "exported_count": len(exported),
        "skipped_count": len(skipped),
        "exported": exported,
        "skipped": skipped,
        "output_files": output_files,
        "output_file_count": len(output_files),
    }
    write_json(artifact_dir / "studyos-dossier-export-summary.json", result)
    append_jsonl(
        trace_path,
        {"event": "studyos_dossier_export.completed", **result, "at": utc_now()},
    )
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
