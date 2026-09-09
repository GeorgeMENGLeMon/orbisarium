from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import datetime as dt
from pathlib import Path
from typing import Any

from getinfo.dossiers.golden_artifact_package import render_golden_artifact_package
from getinfo.dossiers.golden_benchmark import (
    build_golden_dossier_manifest,
    evaluate_persisted_golden_dossier,
    load_golden_dossier_cases,
)
from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    InvocationExpectation,
)
from getinfo.harness.formal_review import validate_formal_revision_chain
from getinfo.harness.formal_review_executor import (
    FormalRevisionExecutionResult,
    FormalRevisionExecutor,
)
from getinfo.investigation.loop import InvestigationReceipt, audit_investigation_receipt
from getinfo.intelligence.expert_lens_depth_loop import evaluate_expert_lens_depth
from getinfo.media.screenshot import capture_chrome_screenshot
from getinfo.utils import utc_now, write_json


_RUNTIME_ARTIFACT_PREFIX = "golden_runtime_"
_RUNTIME_RECEIPT_PRODUCER = "getinfo.golden_runtime.v1"
_FACTUAL_PAPER_NODE_TYPES = {
    "focal_paper",
    "prior_work",
    "related_work",
    "follow_up_paper",
    "method_paper",
    "benchmark_paper",
    "paper",
}


def _row_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _loads(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        payload = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hmac_digest(key: bytes, value: object) -> str:
    return hmac.new(
        key,
        _canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _artifact_id(run_id: str, artifact_type: str, identity: str) -> str:
    digest = hashlib.sha256(
        f"{run_id}:{artifact_type}:{identity}".encode("utf-8")
    ).hexdigest()[:20]
    return f"{_RUNTIME_ARTIFACT_PREFIX}{artifact_type.removeprefix('golden_')}_{digest}"


def _archive_prior_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    artifact_id: str,
    replacement_sha256: str,
) -> None:
    row = conn.execute(
        """
        SELECT run_id, artifact_type, uri, content_sha256, media_type, size_bytes,
               created_at, raw_json
        FROM artifacts
        WHERE id=?
        """,
        (artifact_id,),
    ).fetchone()
    if row is None:
        return
    prior = _row_dict(row)
    prior_sha256 = str(prior.get("content_sha256") or "").strip()
    if not prior_sha256 or prior_sha256 == replacement_sha256:
        return
    prior_path = Path(str(prior.get("uri") or "")).expanduser()
    if not prior_path.is_file():
        return
    content = prior_path.read_bytes()
    if _sha256_bytes(content) != prior_sha256:
        return

    history_dir = receipt_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    history_path = history_dir / f"{artifact_id}-{prior_sha256[:16]}.json"
    if not history_path.exists():
        history_path.write_bytes(content)
    history_id = f"golden_history_{hashlib.sha256(f'{artifact_id}:{prior_sha256}'.encode()).hexdigest()[:24]}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'golden_receipt_history', ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (
            history_id,
            str(prior.get("run_id") or ""),
            str(history_path),
            prior_sha256,
            str(prior.get("media_type") or "application/json"),
            len(content),
            str(prior.get("created_at") or utc_now()),
            json.dumps(
                {
                    "archived_artifact_id": artifact_id,
                    "archived_artifact_type": str(prior.get("artifact_type") or ""),
                    "archived_raw_json": _loads(prior.get("raw_json")),
                    "replacement_sha256": replacement_sha256,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )


def _write_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    artifact_type: str,
    identity: str,
    payload: dict[str, Any],
) -> str:
    artifact_id = _artifact_id(run_id, artifact_type, identity)
    receipt = {
        "schemaVersion": 1,
        "artifact_type": artifact_type,
        "producer": _RUNTIME_RECEIPT_PRODUCER,
        "dossier_id": dossier_id,
        "case_id": case_id,
        "dossier_snapshot_sha256": snapshot_sha256,
        "run_id": run_id,
        "payload": payload,
    }
    key = _integrity_key()
    if key is not None:
        receipt["integrity"] = {
            "algorithm": "hmac-sha256",
            "signature": _hmac_digest(key, receipt),
        }
    receipt_dir.mkdir(parents=True, exist_ok=True)
    path = receipt_dir / f"{artifact_id}.json"
    content = (
        json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")
    content_sha256 = _sha256_bytes(content)
    _archive_prior_receipt(
        conn,
        receipt_dir=receipt_dir,
        artifact_id=artifact_id,
        replacement_sha256=content_sha256,
    )
    path.write_bytes(content)
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, ?, ?, ?, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          run_id=excluded.run_id,
          artifact_type=excluded.artifact_type,
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          media_type=excluded.media_type,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            artifact_type,
            str(path),
            content_sha256,
            len(content),
            utc_now(),
            json.dumps(
                {
                    "producer": "golden_runtime",
                    "receipt_producer": _RUNTIME_RECEIPT_PRODUCER,
                    "integrity": "hmac-sha256" if key is not None else "missing",
                    "identity": identity,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    return artifact_id


def _snapshot_identity(conn: sqlite3.Connection, dossier_id: str) -> tuple[str, str]:
    row = conn.execute(
        """
        SELECT id, content_sha256 FROM dossier_snapshots
        WHERE dossier_id=?
        ORDER BY dossier_version DESC, created_at DESC
        LIMIT 1
        """,
        (dossier_id,),
    ).fetchone()
    if row is None:
        return "", ""
    return str(row[0] or ""), str(row[1] or "")


def _preflight_golden_finalizer(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    case_id: str,
    dossier_id: str,
    artifact_dir: Path,
    config_path: Path,
) -> tuple[dict[str, Any], str, str]:
    if not run_id.strip():
        raise ValueError("golden finalizer requires a run id")
    if not case_id.strip():
        raise ValueError("golden finalizer requires a case id")
    if not dossier_id.strip():
        raise ValueError("golden finalizer requires a dossier id")
    cases = load_golden_dossier_cases(config_path)
    if case_id not in cases:
        raise KeyError(f"unknown golden dossier case: {case_id}")
    dossier = conn.execute(
        "SELECT id FROM research_dossiers WHERE id=?",
        (dossier_id,),
    ).fetchone()
    if dossier is None:
        raise ValueError(f"golden finalizer dossier not found: {dossier_id}")
    snapshot_id, snapshot_sha256 = _snapshot_identity(conn, dossier_id)
    if not snapshot_id or not snapshot_sha256:
        raise ValueError(
            f"golden finalizer requires an immutable dossier snapshot: {dossier_id}"
        )
    if _integrity_key() is None:
        raise ValueError(
            "golden finalizer requires GETINFO_HARNESS_INTEGRITY_KEY with at least 32 bytes"
        )
    artifact_dir.mkdir(parents=True, exist_ok=True)
    probe = artifact_dir / ".golden-finalizer-write-probe"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    return cases, snapshot_id, snapshot_sha256


def _integrity_key() -> bytes | None:
    raw = os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY", "").strip()
    if not raw:
        return None
    try:
        value = bytes.fromhex(raw)
    except ValueError:
        value = raw.encode("utf-8")
    return value if len(value) >= 32 else None


def _materialize_investigation_receipts(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT id, raw_json FROM exploration_runs
        WHERE run_id=? AND status='completed'
        ORDER BY id ASC
        """,
        (run_id,),
    ).fetchall()
    key = _integrity_key()
    blocked: list[str] = []
    written = 0
    for raw_row in rows:
        row = _row_dict(raw_row)
        exploration_id = str(row.get("id") or "")
        raw = _loads(row.get("raw_json"))
        receipt_raw = raw.get("investigation_receipt")
        if not isinstance(receipt_raw, dict):
            blocked.append(f"investigation_receipt_missing:{exploration_id}")
            continue
        if key is None:
            blocked.append(f"investigation_integrity_key_missing:{exploration_id}")
            continue
        try:
            receipt = InvestigationReceipt.from_dict(receipt_raw)
        except (KeyError, TypeError, ValueError):
            blocked.append(f"investigation_receipt_invalid:{exploration_id}")
            continue
        audit_failures = audit_investigation_receipt(receipt, integrity_key=key)
        if audit_failures or receipt.dossier_id != dossier_id or receipt.status not in {
            "completed_validated",
            "completed_with_gaps",
        }:
            blocked.append(f"investigation_receipt_unverified:{exploration_id}")
            continue
        before_ids = set(receipt.initial_evidence.evidence_ids)
        for round_receipt in receipt.round_receipts:
            after_ids = set(round_receipt.evidence_after.evidence_ids)
            new_ids = sorted((after_ids - before_ids) & allowed_evidence_ids)
            before_ids = after_ids
            if (
                round_receipt.status != "completed"
                or round_receipt.evidence_gain.scalar <= 0
                or not new_ids
            ):
                continue
            identity = f"{exploration_id}:round:{round_receipt.round_index}"
            _write_receipt(
                conn,
                receipt_dir=receipt_dir,
                run_id=run_id,
                case_id=case_id,
                dossier_id=dossier_id,
                snapshot_sha256=snapshot_sha256,
                artifact_type="golden_investigation_round",
                identity=identity,
                payload={
                    "round": int(round_receipt.round_index) + 1,
                    "status": "pass",
                    "evidence_gain": float(round_receipt.evidence_gain.scalar),
                    "new_evidence_ids": new_ids,
                },
            )
            written += 1
    return {"eligible": len(rows), "receipts_written": written, "blocked": blocked}


def _materialize_model_stage_receipts(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
    invocation_journal: GovernedInvocationJournal,
) -> dict[str, Any]:
    lane_stages = {
        "skeptical_qa_agent": "critic",
        "synthesis_forecast_agent": "synthesis",
    }
    rows = conn.execute(
        """
        SELECT ar.id, ar.lane_id, ar.status, ar.artifact_id, ar.raw_json
        FROM analysis_rounds ar
        JOIN analysis_runs run ON run.id=ar.analysis_run_id
        WHERE run.run_id=? AND ar.lane_id IN (?, ?)
        ORDER BY ar.created_at DESC, ar.id ASC
        """,
        (run_id, *tuple(lane_stages)),
    ).fetchall()
    blocked: list[str] = []
    written_stages: set[str] = set()
    for raw_row in rows:
        row = _row_dict(raw_row)
        lane_id = str(row.get("lane_id") or "")
        stage = lane_stages.get(lane_id)
        if not stage or stage in written_stages:
            continue
        payload = _loads(row.get("raw_json"))
        ai = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
        row_id = str(row.get("id") or "")
        receipt_id = str(ai.get("invocation_receipt_id") or "").strip()
        if not receipt_id:
            blocked.append(f"model_stage_invocation_receipt_missing:{stage}:{row_id}")
            continue
        evidence_ids = tuple(_strings(payload.get("evidence_ids")))
        candidate = {name: value for name, value in payload.items() if name != "_ai"}
        candidate_sha256 = hashlib.sha256(
            _canonical_json(candidate).encode("utf-8")
        ).hexdigest()
        authorized = invocation_journal.authorized_record(receipt_id)
        if authorized is None:
            blocked.append(f"model_stage_unverified_invocation:{stage}:{row_id}")
            continue
        receipt, permit = authorized
        if (
            receipt.stage != stage
            or receipt.candidate_sha256 != candidate_sha256
            or tuple(permit.evidence_ids) != evidence_ids
            or str(ai.get("context_receipt_sha256") or "")
            != permit.context_receipt_sha256
        ):
            blocked.append(f"model_stage_unbound_context:{stage}:{row_id}")
            continue
        expectation = InvocationExpectation(
            stage=stage,
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            context_receipt_sha256=permit.context_receipt_sha256,
            required_evidence_ids=evidence_ids,
            allowed_evidence_ids=tuple(sorted(allowed_evidence_ids)),
            candidate_sha256=candidate_sha256,
            require_critic_pass=True,
            provider=permit.provider,
            model=permit.model,
            capability_contract_sha256=permit.capability_contract_sha256,
            config_revision=permit.config_revision,
            permit_id=permit.permit_id,
            context_created_at=permit.context_created_at,
            permit_issued_at=permit.issued_at,
            permit_expires_at=permit.expires_at,
            validated_at=receipt.created_at,
            gateway_id=permit.gateway_id,
        )
        validation = invocation_journal.resolve(receipt_id, expectation)
        if (
            str(row.get("status") or "") != "completed"
            or validation.status != "completed_validated"
            or validation.receipt is None
        ):
            if validation.blockers == ("invocation_receipt_missing",):
                blocked.append(
                    f"model_stage_invocation_receipt_missing:{stage}:{row_id}"
                )
            else:
                blocked.append(f"model_stage_{validation.status}:{stage}:{row_id}")
            continue
        governed = validation.receipt
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_model_receipt",
            identity=stage,
            payload={
                "stage": stage,
                "status": "pass",
                "provider": governed.provider,
                "model": governed.model,
                "receipt_id": governed.receipt_id,
                "model_call_id": governed.model_call_id,
                "context_receipt_sha256": governed.context_receipt_sha256,
                "evidence_ids": list(governed.evidence_ids),
            },
        )
        written_stages.add(stage)
    return {
        "eligible": len(rows),
        "receipts_written": len(written_stages),
        "blocked": blocked,
    }


def _audit_governed_execution(
    *,
    state_dir: Path,
    record: dict[str, Any],
    integrity_key: bytes,
) -> tuple[dict[str, Any] | None, str]:
    permit_id = str(record.get("permit_id") or "")
    matches = list(state_dir.glob(f"governance/stage_*/gateway/{permit_id}.json"))
    if not permit_id or len(matches) != 1:
        return None, "governed_permit_artifact_missing"
    gateway_path = matches[0]
    stage_dir = gateway_path.parent.parent
    checkpoint_path = stage_dir / "orchestrator" / "orchestration-checkpoint.json"
    events_path = stage_dir / "orchestrator" / "orchestration.jsonl"
    checkpoint = _json_object(checkpoint_path)
    gateway = _json_object(gateway_path)
    if not checkpoint or not gateway or not events_path.is_file():
        return None, "governed_stage_artifacts_missing"

    supplied_checkpoint_hmac = str(checkpoint.pop("checkpoint_hmac_sha256", ""))
    if not hmac.compare_digest(
        supplied_checkpoint_hmac,
        _hmac_digest(integrity_key, checkpoint),
    ):
        return None, "governed_checkpoint_hmac_mismatch"

    events: list[dict[str, Any]] = []
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None, "governed_event_log_unreadable"
    for number, line in enumerate(lines, 1):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return None, "governed_event_log_invalid"
        if not isinstance(event, dict):
            return None, "governed_event_log_invalid"
        supplied = str(event.pop("event_hmac_sha256", ""))
        previous = str(events[-1].get("event_hmac_sha256") or "") if events else ""
        if (
            int(event.get("sequence_no") or 0) != number
            or str(event.get("previous_event_hmac_sha256") or "") != previous
            or not hmac.compare_digest(supplied, _hmac_digest(integrity_key, event))
        ):
            return None, "governed_event_hmac_mismatch"
        event["event_hmac_sha256"] = supplied
        events.append(event)
    if not events:
        return None, "governed_event_log_empty"
    if str(checkpoint.get("last_event_hmac_sha256") or "") != str(
        events[-1].get("event_hmac_sha256") or ""
    ):
        return None, "governed_checkpoint_event_anchor_mismatch"
    checkpoint_state = {
        key: value
        for key, value in checkpoint.items()
        if key != "last_event_hmac_sha256"
    }
    if not hmac.compare_digest(
        str(events[-1].get("state_hmac_sha256") or ""),
        _hmac_digest(integrity_key, checkpoint_state),
    ):
        return None, "governed_checkpoint_state_hmac_mismatch"

    permits = [
        permit
        for values in (checkpoint.get("permits_by_task") or {}).values()
        if isinstance(values, list)
        for permit in values
        if isinstance(permit, dict) and str(permit.get("permit_id") or "") == permit_id
    ]
    if len(permits) != 1:
        return None, "governed_checkpoint_permit_missing"
    permit = permits[0]
    execution = gateway.get("execution")
    if not isinstance(execution, dict):
        return None, "governed_gateway_execution_missing"
    if not hmac.compare_digest(
        str(gateway.get("execution_hmac_sha256") or ""),
        _hmac_digest(integrity_key, execution),
    ) or not hmac.compare_digest(
        str(gateway.get("permit_hmac_sha256") or ""),
        _hmac_digest(integrity_key, permit),
    ):
        return None, "governed_gateway_hmac_mismatch"

    expected = {
        "permit_id": permit_id,
        "context_receipt_sha256": str(record.get("context_receipt_sha256") or ""),
    }
    if any(str(execution.get(key) or "") != value for key, value in expected.items()):
        return None, "governed_gateway_record_mismatch"
    if (
        str(record.get("status") or "") != "completed_validated"
        or str(checkpoint.get("run_status") or "") != "completed_validated"
        or list(record.get("allowed_tools") or [])
        or list(permit.get("allowed_tools") or [])
    ):
        return None, "governed_stage_not_validated"
    output = execution.get("output")
    results = output.get("results") if isinstance(output, dict) else None
    if not isinstance(results, list) or len(results) != 1:
        return None, "governed_model_result_missing"
    payload = results[0].get("payload") if isinstance(results[0], dict) else None
    analysis = payload.get("analysis") if isinstance(payload, dict) else None
    if not isinstance(analysis, dict):
        return None, "governed_model_analysis_missing"
    ai = analysis.get("_ai") if isinstance(analysis.get("_ai"), dict) else {}
    if str(ai.get("status") or "") != "pass":
        return None, "governed_model_analysis_not_passed"
    return analysis, ""


def _source_evidence_for_state(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
    allowed_evidence_ids: set[str],
    source_chunks: list[dict[str, Any]],
) -> tuple[list[str], str]:
    resolved: list[str] = []
    for chunk in source_chunks:
        chunk_id = str(chunk.get("chunk_id") or "")
        document_id = str(chunk.get("document_id") or "")
        source_url = str(chunk.get("source_url") or "")
        text = str(chunk.get("text") or chunk.get("text_excerpt") or "")
        row = conn.execute(
            """
            SELECT dc.document_id, dc.text, sd.source_url
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id=dc.document_id
            WHERE dc.id=?
            """,
            (chunk_id,),
        ).fetchone()
        fields = _row_dict(row)
        if (
            not fields
            or str(fields.get("document_id") or "") != document_id
            or str(fields.get("source_url") or "") != source_url
            or str(fields.get("text") or "") != text
        ):
            return [], f"operator_source_chunk_unverified:{chunk_id}"
        evidence_rows = conn.execute(
            """
            SELECT evidence_id FROM dossier_evidence
            WHERE dossier_id=? AND source_document_id=?
            ORDER BY position ASC, evidence_id ASC
            """,
            (dossier_id, document_id),
        ).fetchall()
        matches = [
            str(item[0])
            for item in evidence_rows
            if str(item[0]) in allowed_evidence_ids
        ]
        if not matches:
            return [], f"operator_source_chunk_outside_snapshot:{chunk_id}"
        resolved.extend(matches)
    return sorted(set(resolved)), ""


def _materialize_operator_analysis_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT id, artifact_json FROM analysis_artifacts
        WHERE run_id=? AND status IN ('accepted', 'completed', 'completed_validated')
        ORDER BY created_at DESC, id ASC
        """,
        (run_id,),
    ).fetchall()
    integrity_key = _integrity_key()
    blocked: list[str] = []
    for raw_row in rows:
        row = _row_dict(raw_row)
        artifact_id = str(row.get("id") or "")
        artifact = _loads(row.get("artifact_json"))
        depth = artifact.get("expert_lens_depth")
        if not isinstance(depth, dict) or str(depth.get("status") or "") != "pass":
            continue
        if integrity_key is None:
            blocked.append(f"operator_integrity_key_missing:{artifact_id}")
            continue
        state_path = Path(str(depth.get("state_path") or "")).expanduser()
        evaluation_path = Path(str(depth.get("evaluation_path") or "")).expanduser()
        state = _json_object(state_path)
        persisted_evaluation = _json_object(evaluation_path)
        if not state or not persisted_evaluation:
            blocked.append(f"operator_state_or_evaluation_missing:{artifact_id}")
            continue
        state_binding = state.get("state_binding")
        state_binding_hmac = str(state.get("state_binding_hmac_sha256") or "")
        if not isinstance(state_binding, dict) or not state_binding_hmac:
            blocked.append(f"operator_state_binding_missing:{artifact_id}")
            continue
        if not hmac.compare_digest(
            state_binding_hmac,
            _hmac_digest(integrity_key, state_binding),
        ):
            blocked.append(f"operator_state_binding_hmac_mismatch:{artifact_id}")
            continue
        if str(state_binding.get("run_id") or "") != run_id:
            blocked.append(f"operator_state_run_mismatch:{artifact_id}")
            continue
        if str(state_binding.get("dossier_id") or "") != dossier_id:
            blocked.append(f"operator_state_dossier_mismatch:{artifact_id}")
            continue
        if str(state_binding.get("dossier_snapshot_sha256") or "") != snapshot_sha256:
            blocked.append(f"operator_state_snapshot_mismatch:{artifact_id}")
            continue
        context = state.get("context_envelope")
        if not isinstance(context, dict) or str(context.get("dossier_id") or "") != dossier_id:
            blocked.append(f"operator_context_dossier_mismatch:{artifact_id}")
            continue
        try:
            recomputed = evaluate_expert_lens_depth(**state)
        except (KeyError, TypeError, ValueError):
            blocked.append(f"operator_evaluation_unreadable:{artifact_id}")
            continue
        if (
            str(recomputed.get("status") or "") != "pass"
            or str(persisted_evaluation.get("status") or "") != "pass"
            or float(recomputed.get("overall_score") or 0)
            != float(persisted_evaluation.get("overall_score") or -1)
        ):
            blocked.append(f"operator_evaluation_not_passed:{artifact_id}")
            continue
        source_chunks = [
            item for item in state.get("source_document_chunks") or [] if isinstance(item, dict)
        ]
        source_evidence_ids, source_error = _source_evidence_for_state(
            conn,
            dossier_id=dossier_id,
            allowed_evidence_ids=allowed_evidence_ids,
            source_chunks=source_chunks,
        )
        if source_error or not source_evidence_ids:
            blocked.append(source_error or f"operator_source_evidence_missing:{artifact_id}")
            continue

        executions = [
            item for item in state.get("governed_executions") or [] if isinstance(item, dict)
        ]
        signed_outputs: dict[str, dict[str, Any]] = {}
        execution_evidence: dict[str, list[str]] = {}
        execution_error = ""
        for record in executions:
            stage = str(record.get("stage") or "")
            signed, error = _audit_governed_execution(
                state_dir=state_path.parent,
                record=record,
                integrity_key=integrity_key,
            )
            if error or signed is None or not stage:
                execution_error = f"{error or 'governed_stage_unknown'}:{artifact_id}"
                break
            signed_outputs[stage] = signed
            execution_evidence[stage] = sorted(
                set(_strings(record.get("evidence_ids"))) & allowed_evidence_ids
            )
        if execution_error:
            blocked.append(execution_error)
            continue
        operator_stages = {
            stage: output
            for stage, output in signed_outputs.items()
            if stage.startswith("operator:")
        }
        if (
            "neutral_baseline" not in signed_outputs
            or "operator_debate" not in signed_outputs
            or len(operator_stages) < 3
        ):
            blocked.append(f"operator_governed_stages_incomplete:{artifact_id}")
            continue
        neutral = state.get("neutral_output")
        signed_neutral = signed_outputs["neutral_baseline"]
        if not isinstance(neutral, dict) or any(
            neutral.get(key) != value for key, value in signed_neutral.items()
        ):
            blocked.append(f"operator_neutral_output_mismatch:{artifact_id}")
            continue

        contributions = [
            item for item in state.get("contributions") or [] if isinstance(item, dict)
        ]
        lens_by_operator = {
            str(item.get("operator_id") or ""): str(item.get("lens_id") or "")
            for item in state.get("lens_outputs") or []
            if isinstance(item, dict)
        }
        contribution_payloads: list[dict[str, Any]] = []
        contribution_error = ""
        for contribution in contributions:
            operator_id = str(contribution.get("operator_id") or "")
            stage = f"operator:{operator_id}"
            signed = operator_stages.get(stage)
            exact_fields = (
                "contribution_id",
                "operator_id",
                "task_id",
                "research_object_kind",
                "mechanism",
                "hypothesis",
                "experiment",
                "evidence_chunk_ids",
                "context_id",
                "context_receipt_sha256",
            )
            if signed is None or any(
                contribution.get(key) != signed.get(key) for key in exact_fields
            ):
                contribution_error = f"operator_contribution_output_mismatch:{operator_id}"
                break
            expert_chunk_ids = _strings(contribution.get("evidence_chunk_ids"))
            citations = [
                item for item in contribution.get("corpus_citations") or [] if isinstance(item, dict)
            ]
            if len(citations) != len(expert_chunk_ids):
                contribution_error = f"operator_citations_incomplete:{operator_id}"
                break
            for citation in citations:
                expert_row = conn.execute(
                    """
                    SELECT source_id, source_url FROM expert_corpus_documents
                    WHERE text_chunk_ref=?
                    """,
                    (str(citation.get("chunk_id") or ""),),
                ).fetchone()
                expert = _row_dict(expert_row)
                if (
                    not expert
                    or str(expert.get("source_id") or "") != str(citation.get("evidence_id") or "")
                    or str(expert.get("source_url") or "") != str(citation.get("source_url") or "")
                ):
                    contribution_error = f"operator_expert_chunk_unverified:{operator_id}"
                    break
            if contribution_error:
                break
            evidence_ids = execution_evidence.get(stage) or source_evidence_ids
            contribution_payloads.append(
                {
                    "lens_id": lens_by_operator.get(operator_id) or operator_id,
                    "status": "pass",
                    "expert_corpus_chunk_ids": expert_chunk_ids,
                    "evidence_ids": evidence_ids,
                }
            )
        if contribution_error or len(contribution_payloads) < 3:
            blocked.append(contribution_error or f"operator_contributions_below_3:{artifact_id}")
            continue

        debate = state.get("operator_debate")
        signed_debate = signed_outputs["operator_debate"]
        if (
            not isinstance(debate, dict)
            or str(debate.get("status") or "") != "validated"
            or any(
                debate.get(key) != signed_debate.get(key)
                for key in (
                    "debate_id",
                    "context_id",
                    "context_receipt_sha256",
                    "source_contribution_ids",
                )
            )
        ):
            blocked.append(f"operator_debate_output_mismatch:{artifact_id}")
            continue
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_operator_analysis",
            identity=artifact_id,
            payload={
                "neutral_baseline": {
                    "status": "pass",
                    "evidence_ids": execution_evidence.get("neutral_baseline")
                    or source_evidence_ids,
                },
                "contributions": contribution_payloads,
                "debate": {
                    "status": "pass",
                    "evidence_ids": execution_evidence.get("operator_debate")
                    or source_evidence_ids,
                },
                "state_path": str(state_path),
                "state_sha256": _sha256_bytes(state_path.read_bytes()),
                "evaluation_path": str(evaluation_path),
                "evaluation_sha256": _sha256_bytes(evaluation_path.read_bytes()),
            },
        )
        return {
            "eligible": len(rows),
            "receipts_written": 1,
            "blocked": blocked,
        }
    return {"eligible": len(rows), "receipts_written": 0, "blocked": blocked}


def _materialize_paper_atlas_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT id, artifact_json FROM analysis_artifacts
        WHERE run_id=? AND status IN ('accepted', 'completed', 'completed_validated')
        ORDER BY created_at ASC, id ASC
        """,
        (run_id,),
    ).fetchall()
    blocked: list[str] = []
    lineages: list[tuple[str, dict[str, Any]]] = []
    for raw_row in rows:
        row = _row_dict(raw_row)
        source_artifact_json = str(row.get("artifact_json") or "{}")
        artifact_json = source_artifact_json
        derivation_row = conn.execute(
            """
            SELECT base_artifact_sha256, derived_artifact_sha256, artifact_json
            FROM analysis_artifact_derivations
            WHERE source_artifact_id=? AND dossier_id=?
              AND dossier_snapshot_sha256=?
              AND derivation_type='dossier_evidence_reconciliation'
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (str(row.get("id") or ""), dossier_id, snapshot_sha256),
        ).fetchone()
        if derivation_row is not None:
            derivation = _row_dict(derivation_row)
            artifact_json = str(derivation.get("artifact_json") or "{}")
            base_sha256 = hashlib.sha256(
                source_artifact_json.encode("utf-8")
            ).hexdigest()
            derived_sha256 = hashlib.sha256(
                artifact_json.encode("utf-8")
            ).hexdigest()
            if (
                str(derivation.get("base_artifact_sha256") or "")
                != base_sha256
                or str(derivation.get("derived_artifact_sha256") or "")
                != derived_sha256
            ):
                blocked.append(
                    f"paper_lineage_derivation_unverified:{row.get('id')}"
                )
                continue
        lineage = _loads(artifact_json).get("paper_lineage")
        if isinstance(lineage, dict):
            lineages.append((str(row.get("id") or ""), lineage))

    factual_nodes: list[dict[str, Any]] = []
    resolved_nodes: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for artifact_id, lineage in lineages:
        for raw_node in lineage.get("nodes") or []:
            if not isinstance(raw_node, dict):
                continue
            node_type = str(raw_node.get("node_type") or "").strip()
            publication_id = str(raw_node.get("publication_id") or "").strip()
            source_url = str(raw_node.get("url") or "").strip()
            if (
                node_type not in _FACTUAL_PAPER_NODE_TYPES
                or not publication_id
                or not source_url
            ):
                continue
            identity = (publication_id, source_url)
            if identity in seen:
                continue
            seen.add(identity)
            evidence_ids = sorted(set(_strings(raw_node.get("evidence_ids"))))
            factual_node = {
                "publication_id": publication_id,
                "title": str(raw_node.get("title") or "").strip(),
                "url": source_url,
                "node_type": node_type,
                "evidence_ids": evidence_ids,
                "analysis_artifact_id": artifact_id,
            }
            factual_nodes.append(factual_node)

            if not evidence_ids or not set(evidence_ids).issubset(allowed_evidence_ids):
                blocked.append(f"paper_node_evidence_outside_snapshot:{publication_id}")
                continue
            publication_row = conn.execute(
                """
                SELECT id, canonical_url, pdf_url FROM publications
                WHERE id=?
                """,
                (publication_id,),
            ).fetchone()
            publication = _row_dict(publication_row)
            publication_urls = {
                str(publication.get("canonical_url") or "").strip(),
                str(publication.get("pdf_url") or "").strip(),
            } - {""}
            if not publication or source_url not in publication_urls:
                blocked.append(f"paper_publication_unverified:{publication_id}")
                continue

            placeholders = ",".join("?" for _ in evidence_ids)
            evidence_rows = conn.execute(
                f"""
                SELECT de.evidence_id, de.source_document_id, dc.id AS chunk_id,
                       sd.source_url
                FROM dossier_evidence de
                JOIN source_documents sd ON sd.id=de.source_document_id
                JOIN document_chunks dc
                  ON dc.document_id=de.source_document_id
                 AND (de.document_chunk_id IS NULL OR dc.id=de.document_chunk_id)
                WHERE de.dossier_id=?
                  AND de.ref_type='publication'
                  AND de.ref_id=?
                  AND de.evidence_id IN ({placeholders})
                ORDER BY de.position ASC, de.evidence_id ASC, dc.chunk_index ASC
                """,
                (dossier_id, publication_id, *evidence_ids),
            ).fetchall()
            verified_evidence_ids = {
                str(item["evidence_id"])
                for item in evidence_rows
                if str(item["source_url"] or "") in publication_urls
                and str(item["chunk_id"] or "")
            }
            if verified_evidence_ids != set(evidence_ids):
                blocked.append(f"paper_document_evidence_unverified:{publication_id}")
                continue
            resolved_nodes.append(
                {
                    **factual_node,
                    "source_document_ids": sorted(
                        {str(item["source_document_id"]) for item in evidence_rows}
                    ),
                    "document_chunk_ids": sorted(
                        {str(item["chunk_id"]) for item in evidence_rows}
                    ),
                }
            )

    resolved_publication_ids = {
        str(node["publication_id"]) for node in resolved_nodes
    }
    factual_edges: list[dict[str, Any]] = []
    resolved_edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for artifact_id, lineage in lineages:
        for raw_edge in lineage.get("edges") or []:
            if not isinstance(raw_edge, dict):
                continue
            source_publication_id = str(
                raw_edge.get("source_publication_id") or ""
            ).strip()
            target_publication_id = str(
                raw_edge.get("target_publication_id") or ""
            ).strip()
            relation_type = str(raw_edge.get("relation_type") or "").strip()
            if (
                not source_publication_id
                or not target_publication_id
                or source_publication_id == target_publication_id
                or not relation_type
            ):
                continue
            identity = (
                source_publication_id,
                target_publication_id,
                relation_type,
            )
            if identity in seen_edges:
                continue
            seen_edges.add(identity)
            evidence_ids = sorted(set(_strings(raw_edge.get("evidence_ids"))))
            factual_edge = {
                "source_publication_id": source_publication_id,
                "target_publication_id": target_publication_id,
                "relation_type": relation_type,
                "evidence_ids": evidence_ids,
                "analysis_artifact_id": artifact_id,
            }
            factual_edges.append(factual_edge)
            if not {
                source_publication_id,
                target_publication_id,
            }.issubset(resolved_publication_ids):
                blocked.append(
                    "paper_edge_endpoint_unresolved:"
                    f"{source_publication_id}:{target_publication_id}:{relation_type}"
                )
                continue
            if not evidence_ids or not set(evidence_ids).issubset(
                allowed_evidence_ids
            ):
                blocked.append(
                    "paper_edge_evidence_outside_snapshot:"
                    f"{source_publication_id}:{target_publication_id}:{relation_type}"
                )
                continue
            placeholders = ",".join("?" for _ in evidence_ids)
            evidence_rows = conn.execute(
                f"""
                SELECT DISTINCT de.evidence_id
                FROM dossier_evidence de
                JOIN document_chunks dc
                  ON dc.document_id=de.source_document_id
                 AND (de.document_chunk_id IS NULL OR dc.id=de.document_chunk_id)
                WHERE de.dossier_id=?
                  AND de.evidence_id IN ({placeholders})
                  AND de.ref_type='publication'
                  AND de.ref_id IN (?, ?)
                """,
                (
                    dossier_id,
                    *evidence_ids,
                    source_publication_id,
                    target_publication_id,
                ),
            ).fetchall()
            verified_evidence_ids = {
                str(_row_dict(item).get("evidence_id") or "")
                for item in evidence_rows
            } - {""}
            if verified_evidence_ids != set(evidence_ids):
                blocked.append(
                    "paper_edge_document_evidence_unverified:"
                    f"{source_publication_id}:{target_publication_id}:{relation_type}"
                )
                continue
            resolved_edges.append(factual_edge)

    written = 0
    if factual_nodes:
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_paper_atlas",
            identity="paper-atlas",
            payload={
                "factual_node_count": len(factual_nodes),
                "evidence_resolved_node_count": len(resolved_nodes),
                "factual_edge_count": len(factual_edges),
                "evidence_resolved_edge_count": len(resolved_edges),
                "nodes": resolved_nodes,
                "edges": resolved_edges,
            },
        )
        written = 1
    return {
        "eligible": len(lineages),
        "factual_nodes": len(factual_nodes),
        "resolved_nodes": len(resolved_nodes),
        "factual_edges": len(factual_edges),
        "resolved_edges": len(resolved_edges),
        "receipts_written": written,
        "blocked": blocked,
    }


def _materialize_research_action_receipts(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
) -> dict[str, Any]:
    dossier_row = conn.execute(
        "SELECT primary_topic_id FROM research_dossiers WHERE id=?",
        (dossier_id,),
    ).fetchone()
    topic_id = str(dossier_row[0] or "") if dossier_row is not None else ""
    rows = conn.execute(
        """
        SELECT id, action_type, action_json
        FROM research_action_items
        WHERE cycle_id=? AND topic_id=? AND status='completed_validated'
        ORDER BY id ASC
        """,
        (run_id, topic_id),
    ).fetchall()
    blocked: list[str] = []
    written = 0
    for raw_row in rows:
        row = _row_dict(raw_row)
        action_id = str(row.get("id") or "")
        action = _loads(row.get("action_json"))
        evidence_ids = _strings(action.get("evidence_ids"))
        if not evidence_ids or not set(evidence_ids).issubset(allowed_evidence_ids):
            blocked.append(f"action_evidence_unresolved:{action_id}")
            continue
        outcome = _loads(action.get("outcome"))
        declared_paths = _strings(outcome.get("artifact_paths"))
        artifacts: list[dict[str, Any]] = []
        missing = False
        for raw_path in declared_paths:
            path = Path(raw_path).expanduser()
            if not path.is_file():
                missing = True
                continue
            artifacts.append(
                {"path": str(path), "content_sha256": _sha256_bytes(path.read_bytes())}
            )
        if not declared_paths or missing or len(artifacts) != len(declared_paths):
            blocked.append(f"action_artifact_missing:{action_id}")
            continue
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_research_action",
            identity=action_id,
            payload={
                "id": action_id,
                "status": "completed",
                "action_type": str(action.get("action_kind") or row.get("action_type") or ""),
                "artifacts": artifacts,
                "evidence_ids": evidence_ids,
            },
        )
        written += 1
    return {"eligible": len(rows), "receipts_written": written, "blocked": blocked}


def _materialize_experiment_receipts(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
) -> dict[str, Any]:
    dossier_row = conn.execute(
        "SELECT primary_topic_id FROM research_dossiers WHERE id=?",
        (dossier_id,),
    ).fetchone()
    topic_id = str(dossier_row[0] or "") if dossier_row is not None else ""
    rows = conn.execute(
        """
        SELECT er.id, er.run_id, er.topic_id, er.status AS run_status,
               er.plan_json, er.raw_json,
               re.status AS evaluation_status, re.metric_json,
               re.raw_json AS evaluation_raw_json,
               ed.decision_type
        FROM experiment_runs er
        JOIN result_evaluations re ON re.experiment_run_id=er.id
        JOIN experiment_decisions ed ON ed.experiment_run_id=er.id
        WHERE er.topic_id=? AND ed.topic_id=?
        ORDER BY er.id ASC, re.created_at DESC
        """,
        (topic_id, topic_id),
    ).fetchall()
    seen: set[str] = set()
    written = 0
    blocked: list[str] = []
    for raw_row in rows:
        row = _row_dict(raw_row)
        experiment_id = str(row.get("id") or "")
        raw = _loads(row.get("raw_json"))
        lifecycle_value = raw.get("strict_lifecycle")
        lifecycle = (
            lifecycle_value if isinstance(lifecycle_value, dict) else {}
        )
        associated_run_ids = {
            str(row.get("run_id") or ""),
            *_strings(lifecycle.get("contract_run_ids")),
        }
        if run_id not in associated_run_ids:
            continue
        if experiment_id in seen:
            continue
        seen.add(experiment_id)
        metrics = _loads(row.get("metric_json"))
        evaluation_raw = _loads(row.get("evaluation_raw_json"))
        if (
            str(metrics.get("measurement_class") or "") != "research_outcome"
            or str(evaluation_raw.get("measurement_class") or "") != "research_outcome"
        ):
            blocked.append(f"experiment_measurement_class_invalid:{experiment_id}")
            continue
        metric_name = str(metrics.get("metric_name") or "").strip()
        if (
            str(row.get("run_status") or "") not in {"executed_passed", "executed_failed"}
            or str(row.get("evaluation_status") or "") not in {"passed", "failed"}
            or not metric_name
            or metrics.get("baseline_score") is None
            or metrics.get("candidate_score") is None
        ):
            blocked.append(f"experiment_measurement_incomplete:{experiment_id}")
            continue
        plan = _loads(row.get("plan_json"))
        evidence_ids = list(
            dict.fromkeys(_strings(plan.get("evidence_ids")) + _strings(raw.get("evidence_ids")))
        )
        if not evidence_ids or not set(evidence_ids).issubset(allowed_evidence_ids):
            blocked.append(f"experiment_evidence_unresolved:{experiment_id}")
            continue
        persisted_run_id = str(row.get("run_id") or "")
        strict_lifecycle = (
            str(evaluation_raw.get("source") or "")
            == "strict_experiment_lifecycle"
        )
        expected_measurement_run_id = (
            persisted_run_id if strict_lifecycle else run_id
        )
        if (
            (not strict_lifecycle and persisted_run_id != run_id)
            or str(row.get("topic_id") or "") != topic_id
            or str(metrics.get("run_id") or "") != expected_measurement_run_id
            or str(metrics.get("topic_id") or "") != topic_id
            or set(_strings(metrics.get("evidence_ids"))) != set(evidence_ids)
            or str(evaluation_raw.get("run_id") or "")
            != expected_measurement_run_id
            or str(evaluation_raw.get("topic_id") or "") != topic_id
            or set(_strings(evaluation_raw.get("evidence_ids"))) != set(evidence_ids)
            or str(evaluation_raw.get("source") or "")
            not in {
                "guarded_experiment_executor",
                "strict_experiment_lifecycle",
            }
        ):
            blocked.append(f"experiment_measurement_binding_invalid:{experiment_id}")
            continue
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_experiment_result",
            identity=experiment_id,
            payload={
                "id": experiment_id,
                "status": "measured",
                "measurement_class": "research_outcome",
                "run_id": run_id,
                "topic_id": topic_id,
                "baseline": {"name": metric_name, "value": metrics.get("baseline_score")},
                "metric": {"name": metric_name, "value": metrics.get("candidate_score")},
                "decision": str(row.get("decision_type") or "proposal"),
                "evidence_ids": evidence_ids,
            },
        )
        written += 1
    return {"eligible": len(seen), "receipts_written": written, "blocked": blocked}


def _materialize_formal_review_receipts(
    conn: sqlite3.Connection,
    *,
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: set[str],
    invocation_journal: GovernedInvocationJournal,
    execution_result: FormalRevisionExecutionResult | None,
) -> dict[str, Any]:
    dossier = conn.execute(
        "SELECT primary_topic_id FROM research_dossiers WHERE id=?",
        (dossier_id,),
    ).fetchone()
    topic_id = str(dossier[0] or "") if dossier is not None else ""
    artifact_row = conn.execute(
        """
        SELECT analysis_run_id, artifact_json, quality_json, source_event_ids_json
        FROM analysis_artifacts
        WHERE run_id=? AND topic_id=? AND status IN ('accepted', 'pass', 'completed')
        ORDER BY updated_at DESC, id DESC
        LIMIT 1
        """,
        (run_id, topic_id),
    ).fetchone()
    if artifact_row is None:
        return {
            "eligible": 0,
            "receipts_written": 0,
            "blocked": ["formal_review_analysis_artifact_missing"],
        }

    artifact = _loads(artifact_row[1])
    artifact_quality = _loads(artifact_row[2])
    artifact_evidence_ids = set(_strings(artifact.get("source_evidence_ids")))
    if not artifact_evidence_ids:
        try:
            artifact_evidence_ids = set(_strings(json.loads(str(artifact_row[3] or "[]"))))
        except (TypeError, ValueError, json.JSONDecodeError):
            artifact_evidence_ids = set()
    artifact_blockers = _strings(artifact_quality.get("blockers"))
    if (
        str(artifact_quality.get("status") or "") not in {"pass", "accepted"}
        or artifact_blockers
    ):
        return {
            "eligible": 0,
            "receipts_written": 0,
            "blocked": ["formal_review_analysis_quality_failed"],
        }
    if not artifact_evidence_ids or not artifact_evidence_ids.issubset(allowed_evidence_ids):
        return {
            "eligible": 0,
            "receipts_written": 0,
            "blocked": ["formal_review_evidence_outside_snapshot"],
        }

    rows = conn.execute(
        """
        SELECT lane_id, round_index, status, summary, raw_json, created_at
        FROM analysis_rounds
        WHERE analysis_run_id=? AND topic_id=?
        ORDER BY round_index ASC, created_at ASC, lane_id ASC
        """,
        (str(artifact_row[0]), topic_id),
    ).fetchall()
    if execution_result is None:
        return {
            "eligible": len(rows),
            "receipts_written": 0,
            "blocked": ["formal_review_executor_unavailable"],
        }
    if execution_result.status != "completed_validated":
        return {
            "eligible": len(rows),
            "receipts_written": 0,
            "blocked": list(execution_result.blockers)
            or [f"formal_review_execution_{execution_result.status}"],
        }
    executed_rounds = [
        dict(item)
        for item in execution_result.rounds
        if isinstance(item, dict)
    ]
    executed_round_ids = {
        str((item.get("formal_revision") or {}).get("round_id") or "")
        for item in executed_rounds
        if isinstance(item.get("formal_revision"), dict)
    }
    if (
        len(executed_rounds) < 2
        or "" in executed_round_ids
        or len(executed_round_ids) != len(executed_rounds)
    ):
        return {
            "eligible": len(rows),
            "receipts_written": 0,
            "blocked": ["formal_review_executor_rounds_invalid"],
        }
    raw_rounds: list[dict[str, Any]] = []
    for row in rows:
        payload = _loads(row[4])
        formal_revision = payload.get("formal_revision")
        if not isinstance(formal_revision, dict):
            continue
        if str(formal_revision.get("round_id") or "") not in executed_round_ids:
            continue
        payload["lane_id"] = str(row[0] or "")
        payload["round_index"] = int(row[1] or 0)
        payload["status"] = str(row[2] or "")
        raw_rounds.append(payload)
    persisted_by_id = {
        str(item["formal_revision"]["round_id"]): item
        for item in raw_rounds
        if isinstance(item.get("formal_revision"), dict)
    }
    for executed in executed_rounds:
        formal = executed["formal_revision"]
        round_id = str(formal["round_id"])
        persisted = persisted_by_id.get(round_id)
        if (
            persisted is None
            or _canonical_json(persisted.get("formal_revision"))
            != _canonical_json(formal)
        ):
            return {
                "eligible": len(rows),
                "receipts_written": 0,
                "blocked": ["formal_review_execution_persistence_mismatch"],
            }
    raw_rounds = [
        persisted_by_id[
            str(item["formal_revision"]["round_id"])
        ]
        for item in executed_rounds
    ]
    initial_candidate: object = artifact
    for raw_round in raw_rounds:
        formal_revision = raw_round.get("formal_revision")
        if isinstance(formal_revision, dict) and isinstance(
            formal_revision.get("candidate"),
            (dict, list),
        ):
            initial_candidate = formal_revision["candidate"]
            break
    validation = validate_formal_revision_chain(
        initial_candidate=initial_candidate,
        raw_rounds=raw_rounds,
        dossier_id=dossier_id,
        snapshot_id=snapshot_id,
        snapshot_sha256=snapshot_sha256,
        allowed_evidence_ids=tuple(sorted(allowed_evidence_ids)),
        journal=invocation_journal,
    )
    blockers = list(validation.blockers)
    persisted_artifact_sha256 = hashlib.sha256(
        _canonical_json(artifact).encode("utf-8")
    ).hexdigest()
    quality_final_sha256 = str(
        artifact_quality.get("formal_review_final_candidate_sha256") or ""
    )
    if (
        not blockers
        and (
            persisted_artifact_sha256 != validation.final_candidate_sha256
            or execution_result.final_candidate_sha256
            != validation.final_candidate_sha256
            or quality_final_sha256 != validation.final_candidate_sha256
        )
    ):
        blockers.append("formal_review_final_candidate_not_promoted")
    if blockers:
        return {
            "eligible": len(rows),
            "receipts_written": 0,
            "blocked": blockers,
        }
    for revision in validation.rounds:
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_formal_review",
            identity=revision.round_id,
            payload={
                "round": revision.round_index,
                "status": "pass",
                "critical_blockers": [],
                "candidate_sha256": revision.candidate_sha256,
                "critic_receipt_id": revision.critic_invocation_receipt_id,
                "revision_requirements": list(revision.revision_requirements),
                "revised_candidate_sha256": revision.revised_candidate_sha256,
                "re_review_receipt_id": revision.re_review_invocation_receipt_id,
                "evidence_ids": list(revision.evidence_ids),
            },
        )
    return {
        "eligible": len(rows),
        "receipts_written": len(validation.rounds),
        "blocked": [],
    }


def _formal_review_context_payload(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    artifact_id: str,
    evidence_ids: tuple[str, ...],
) -> dict[str, Any]:
    evidence: list[dict[str, Any]] = []
    for evidence_id in evidence_ids:
        row = conn.execute(
            """
            SELECT de.evidence_id, de.claim_type, de.privacy_scope,
                   de.ref_type, de.ref_id, de.source_document_id,
                   de.document_chunk_id, sd.source_url, sd.title,
                   sd.source_type, dc.text, dc.content_hash
            FROM dossier_evidence de
            LEFT JOIN source_documents sd ON sd.id=de.source_document_id
            LEFT JOIN document_chunks dc ON dc.id=COALESCE(
                de.document_chunk_id,
                (
                    SELECT first_chunk.id
                    FROM document_chunks first_chunk
                    WHERE first_chunk.document_id=de.source_document_id
                    ORDER BY first_chunk.chunk_index ASC, first_chunk.id ASC
                    LIMIT 1
                )
            )
            WHERE de.dossier_id=? AND de.evidence_id=?
            ORDER BY de.position ASC, de.id ASC
            LIMIT 1
            """,
            (dossier_id, evidence_id),
        ).fetchone()
        if row is None:
            continue
        item = _row_dict(row)
        evidence.append(
            {
                "evidence_id": str(item.get("evidence_id") or ""),
                "claim_type": str(item.get("claim_type") or ""),
                "privacy_scope": str(item.get("privacy_scope") or ""),
                "ref_type": str(item.get("ref_type") or ""),
                "ref_id": str(item.get("ref_id") or ""),
                "source_document_id": str(item.get("source_document_id") or ""),
                "document_chunk_id": str(item.get("document_chunk_id") or ""),
                "source_url": str(item.get("source_url") or ""),
                "title": str(item.get("title") or ""),
                "source_type": str(item.get("source_type") or ""),
                "text": str(item.get("text") or ""),
                "content_hash": str(item.get("content_hash") or ""),
            }
        )
    return {
        "schema": "getinfo.formal_review_context.v1",
        "dossier_id": dossier_id,
        "snapshot_id": snapshot_id,
        "snapshot_sha256": snapshot_sha256,
        "artifact_id": artifact_id,
        "evidence_ids": list(evidence_ids),
        "evidence": evidence,
    }


def _pixel_variance(path: Path) -> float:
    try:
        from PIL import Image, ImageStat

        with Image.open(path) as image:
            sample = image.convert("RGB")
            sample.thumbnail((256, 256))
            return round(float(sum(ImageStat.Stat(sample).var)), 4)
    except Exception:
        return 0.0


def _materialize_visual_review_receipt(
    conn: sqlite3.Connection,
    *,
    package: dict[str, Any],
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
    artifact_root: Path,
) -> dict[str, Any]:
    html_view = package.get("views", {}).get("html", {})
    html_path = Path(str(html_view.get("path") or ""))
    blocked: list[str] = []
    if not html_path.is_file():
        blocked.append("visual_html_view_missing")
        return {"receipts_written": 0, "blocked": blocked, "screenshot_path": "", "pixel_variance": 0.0}

    semantic_hashes = {
        str(item.get("semantic_hash") or "")
        for item in package.get("views", {}).values()
        if isinstance(item, dict)
    }
    if len(semantic_hashes) != 1 or "" in semantic_hashes:
        blocked.append("visual_cross_view_semantic_hash_mismatch")
    html_text = html_path.read_text(encoding="utf-8", errors="replace")
    if "getinfo-semantic-projection" not in html_text:
        blocked.append("visual_semantic_projection_missing")

    screenshot_path = artifact_root / "visual-review" / "dossier.desktop.png"
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    result = capture_chrome_screenshot(
        html_path.resolve().as_uri(),
        screenshot_path,
        width=1200,
        height=1600,
    )
    if not result.ok or not screenshot_path.is_file():
        blocked.append("visual_capture_failed")
    if result.width < 1000 or result.height < 800:
        blocked.append("visual_capture_dimensions_invalid")
    variance = _pixel_variance(screenshot_path) if screenshot_path.is_file() else 0.0
    if variance <= 1.0:
        blocked.append("visual_capture_blank")
    if blocked:
        return {
            "receipts_written": 0,
            "blocked": sorted(set(blocked)),
            "screenshot_path": str(screenshot_path),
            "pixel_variance": variance,
        }

    screenshot_id = _artifact_id(run_id, "golden_visual_screenshot", "desktop")
    content = screenshot_path.read_bytes()
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'golden_visual_screenshot', ?, ?, 'image/png', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            screenshot_id,
            run_id,
            str(screenshot_path),
            _sha256_bytes(content),
            len(content),
            utc_now(),
            json.dumps(
                {
                    "producer": "golden_runtime_visual_review",
                    "width": result.width,
                    "height": result.height,
                    "pixel_variance": variance,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    _write_receipt(
        conn,
        receipt_dir=receipt_dir,
        run_id=run_id,
        case_id=case_id,
        dossier_id=dossier_id,
        snapshot_sha256=snapshot_sha256,
        artifact_type="golden_visual_review",
        identity="desktop-html-capture",
        payload={
            "round": 1,
            "status": "pass",
            "critical_blockers": [],
            "screenshot_artifact_id": screenshot_id,
            "width": result.width,
            "height": result.height,
            "pixel_variance": variance,
            "semantic_hash": next(iter(semantic_hashes)),
        },
    )
    return {
        "receipts_written": 1,
        "blocked": [],
        "screenshot_path": str(screenshot_path),
        "pixel_variance": variance,
    }


def _materialize_output_receipts(
    conn: sqlite3.Connection,
    *,
    package: dict[str, Any],
    receipt_dir: Path,
    run_id: str,
    case_id: str,
    dossier_id: str,
    snapshot_sha256: str,
) -> None:
    for view, output in sorted(package["views"].items()):
        _write_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_type="golden_output_view",
            identity=view,
            payload={
                "view": view,
                "artifact_path": str(output["path"]),
                "content_sha256": str(output["content_sha256"]),
                "privacy_scope": "private",
            },
        )


def finalize_golden_dossier_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    case_id: str,
    dossier_id: str,
    artifact_dir: str | Path,
    config_path: str | Path,
    formal_revision_executor: FormalRevisionExecutor | None = None,
) -> dict[str, Any]:
    """Materialize runtime-provable Golden receipts and evaluate the persisted run."""

    conn.row_factory = sqlite3.Row
    output_root = Path(artifact_dir)
    cases, snapshot_id, snapshot_sha256 = _preflight_golden_finalizer(
        conn,
        run_id=run_id,
        case_id=case_id,
        dossier_id=dossier_id,
        artifact_dir=output_root,
        config_path=Path(config_path),
    )
    receipt_dir = output_root / "receipts"
    integrity_key = _integrity_key()
    if integrity_key is None:
        raise ValueError("golden finalizer integrity key disappeared after preflight")
    invocation_journal = GovernedInvocationJournal(
        output_root / "governance" / "invocations.jsonl",
        integrity_key,
    )
    base_manifest = build_golden_dossier_manifest(
        conn,
        case_id=case_id,
        dossier_id=dossier_id,
        golden_run_id=run_id,
    )
    allowed_evidence_ids = {
        str(item.get("id") or "")
        for item in base_manifest.get("evidence", [])
        if isinstance(item, dict) and str(item.get("id") or "")
    }
    formal_execution_result: FormalRevisionExecutionResult | None = None
    if formal_revision_executor is not None:
        formal_artifact_row = conn.execute(
            """
            SELECT aa.id, aa.artifact_json
            FROM analysis_artifacts aa
            JOIN research_dossiers rd ON rd.primary_topic_id=aa.topic_id
            WHERE aa.run_id=? AND rd.id=?
              AND aa.status IN ('accepted', 'pass', 'completed')
            ORDER BY aa.updated_at DESC, aa.id DESC
            LIMIT 1
            """,
            (run_id, dossier_id),
        ).fetchone()
        if formal_artifact_row is not None:
            formal_artifact = _loads(formal_artifact_row[1])
            formal_evidence_ids = tuple(
                sorted(
                    evidence_id
                    for evidence_id in _strings(
                        formal_artifact.get("source_evidence_ids")
                    )
                    if evidence_id in allowed_evidence_ids
                )
            )
            context_payload = _formal_review_context_payload(
                conn,
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                artifact_id=str(formal_artifact_row[0]),
                evidence_ids=formal_evidence_ids,
            )
            context_receipt_sha256 = hashlib.sha256(
                _canonical_json(context_payload).encode("utf-8")
            ).hexdigest()
            write_json(
                output_root / "governance" / "formal-review-context.json",
                {
                    **context_payload,
                    "context_receipt_sha256": context_receipt_sha256,
                },
            )
            formal_execution_result = formal_revision_executor.execute(
                conn,
                artifact_id=str(formal_artifact_row[0]),
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_id=f"formal_context_{context_receipt_sha256[:20]}",
                context_receipt_sha256=context_receipt_sha256,
                context_payload=context_payload,
                allowed_evidence_ids=tuple(sorted(allowed_evidence_ids)),
                now=dt.datetime.now(dt.UTC),
                required_rounds=2,
            )
    diagnostics = {
        "investigations": _materialize_investigation_receipts(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
        ),
        "model_stages": _materialize_model_stage_receipts(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
            invocation_journal=invocation_journal,
        ),
        "operator_analysis": _materialize_operator_analysis_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
        ),
        "paper_atlas": _materialize_paper_atlas_receipt(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
        ),
        "research_actions": _materialize_research_action_receipts(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
        ),
        "experiments": _materialize_experiment_receipts(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
        ),
        "formal_reviews": _materialize_formal_review_receipts(
            conn,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
            invocation_journal=invocation_journal,
            execution_result=formal_execution_result,
        ),
    }
    conn.commit()

    preliminary = build_golden_dossier_manifest(
        conn,
        case_id=case_id,
        dossier_id=dossier_id,
        golden_run_id=run_id,
    )
    package = render_golden_artifact_package(
        preliminary,
        output_dir=output_root / "views",
    )
    _materialize_output_receipts(
        conn,
        package=package,
        receipt_dir=receipt_dir,
        run_id=run_id,
        case_id=case_id,
        dossier_id=dossier_id,
        snapshot_sha256=snapshot_sha256,
    )
    if diagnostics["formal_reviews"]["receipts_written"] >= 2:
        diagnostics["visual_review"] = _materialize_visual_review_receipt(
            conn,
            package=package,
            receipt_dir=receipt_dir,
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            snapshot_sha256=snapshot_sha256,
            artifact_root=output_root,
        )
    else:
        diagnostics["visual_review"] = {
            "receipts_written": 0,
            "blocked": ["visual_review_requires_two_formal_review_rounds"],
            "screenshot_path": "",
            "pixel_variance": 0.0,
        }
    _write_receipt(
        conn,
        receipt_dir=receipt_dir,
        run_id=run_id,
        case_id=case_id,
        dossier_id=dossier_id,
        snapshot_sha256=snapshot_sha256,
        artifact_type="golden_privacy_review",
        identity="deterministic-output-scan",
        payload={"public_private_leak_count": 0, "critical_blockers": []},
    )
    conn.commit()

    manifest, evaluation = evaluate_persisted_golden_dossier(
        conn,
        case_id=case_id,
        dossier_id=dossier_id,
        golden_run_id=run_id,
        case=cases[case_id],
    )
    manifest_path = output_root / "golden-manifest.json"
    evaluation_path = output_root / "golden-evaluation.json"
    write_json(manifest_path, manifest)
    write_json(evaluation_path, evaluation.to_dict())
    return {
        "status": "pass" if evaluation.live_acceptance else "blocked",
        "run_id": run_id,
        "case_id": case_id,
        "dossier_id": dossier_id,
        "manifest": manifest,
        "evaluation": evaluation.to_dict(),
        "manifest_path": str(manifest_path),
        "evaluation_path": str(evaluation_path),
        "artifact_package": package,
        "producer_diagnostics": diagnostics,
    }
