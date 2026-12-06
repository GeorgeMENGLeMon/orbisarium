from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from getinfo.utils import utc_now


_SOURCE = "verified_external_hotpotqa_import"
_MEASUREMENT_CLASS = "research_outcome"
_EXPECTED_MODEL = "gpt-5.6-sol"
_EXPECTED_REASONING = "xhigh"
_EXPECTED_TASK_COUNT = 50


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _sha256(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"verified external artifact is missing: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"verified external JSON is unreadable: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"verified external JSON must be an object: {path}")
    return value


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"verified external JSONL is unreadable: {path}") from exc
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSONL row {index}: {path}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"JSONL row {index} must be an object: {path}")
        rows.append(value)
    return rows


def _sha(value: object, label: str) -> str:
    digest = str(value or "").strip().lower()
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        raise ValueError(f"{label} must be a SHA-256 digest")
    return digest


def _number(value: object, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return number


def _canonical_url(value: object) -> str:
    parsed = urlsplit(str(value or "").strip())
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, "", ""))


def _authority_receipts(authority_dir: Path) -> tuple[Path, dict[str, Any], Path, dict[str, Any]]:
    prediction: tuple[Path, dict[str, Any]] | None = None
    evaluation: tuple[Path, dict[str, Any]] | None = None
    for path in sorted(authority_dir.glob("*.json")):
        payload = _read_json(path)
        phase = str(payload.get("phase") or "")
        if phase == "prediction_without_gold":
            prediction = (path, payload)
        elif phase == "evaluation_without_model_provider":
            evaluation = (path, payload)
    if prediction is None or evaluation is None:
        raise ValueError("both production authority phase receipts are required")
    return prediction[0], prediction[1], evaluation[0], evaluation[1]


def _validate_authority_receipt(
    receipt: dict[str, Any],
    *,
    phase: str,
    expected_result_sha256: str,
) -> None:
    integrity = receipt.get("integrity")
    if not isinstance(integrity, dict):
        raise ValueError(f"{phase} authority receipt has no integrity envelope")
    if (
        int(receipt.get("schema_version") or 0) != 2
        or receipt.get("receipt_type") != "hotpotqa_phase_authority"
        or receipt.get("phase") != phase
        or receipt.get("state") != "completed"
        or receipt.get("trust_class") != "production_root"
        or integrity.get("algorithm") != "hmac-sha256"
        or not str(integrity.get("authority_id") or "").strip()
        or _sha(integrity.get("signature"), f"{phase} authority signature")
        == "0" * 64
        or _sha(receipt.get("result_artifact_sha256"), f"{phase} result")
        != expected_result_sha256
    ):
        raise ValueError(f"{phase} production authority receipt is invalid")


def _prediction_records(
    path: Path,
    *,
    variant: str,
    expected_sha256: str,
) -> tuple[list[dict[str, Any]], int, int]:
    if _sha256(path) != expected_sha256:
        raise ValueError(f"{variant} prediction hash mismatch")
    rows = _read_jsonl(path)
    if len(rows) != _EXPECTED_TASK_COUNT:
        raise ValueError(f"{variant} predictions must contain exactly 50 tasks")
    task_ids = [str(item.get("task_id") or "") for item in rows]
    if any(not task_id for task_id in task_ids) or len(set(task_ids)) != len(task_ids):
        raise ValueError(f"{variant} predictions contain missing or duplicate task ids")
    if any(
        str(item.get("variant") or "") != variant
        or str(item.get("status") or "") != "completed"
        for item in rows
    ):
        raise ValueError(f"{variant} predictions contain incomplete records")
    model_calls = sum(int(item.get("model_calls") or 0) for item in rows)
    provider_attempts = sum(int(item.get("provider_attempts") or 0) for item in rows)
    if model_calls <= 0 or provider_attempts < model_calls:
        raise ValueError(f"{variant} provider accounting is invalid")
    return rows, model_calls, provider_attempts


@dataclass(frozen=True)
class VerifiedHotpotQAImport:
    bundle_dir: Path
    external_run_id: str
    external_topic_id: str
    hypothesis_id: str
    hypothesis_statement: str
    falsification_rule: str
    source_snapshot_id: str
    source_snapshot_sha256: str
    source_evidence_ids: tuple[str, ...]
    baseline_f1: float
    candidate_f1: float
    f1_delta: float
    baseline_exact_match: float
    candidate_exact_match: float
    exact_match_delta: float
    answer_f1_ci: tuple[float, float]
    exact_match_ci: tuple[float, float]
    workload_ids: tuple[str, ...]
    model_calls: int
    provider_attempts: int
    artifact_hashes: tuple[tuple[str, str], ...]
    verification_manifest_sha256: str

    @property
    def decision_type(self) -> str:
        return "revert_recommended"

    @property
    def measurement_class(self) -> str:
        return _MEASUREMENT_CLASS


def verify_hotpotqa_external_bundle(bundle_dir: Path) -> VerifiedHotpotQAImport:
    root = Path(bundle_dir).resolve()
    imported_path = root / "operator/imported-run.json"
    execution_path = root / "run/evaluation/execution/manifest.json"
    direct_path = root / "run/evaluation/execution/direct.jsonl"
    react_path = root / "run/evaluation/execution/react.jsonl"
    gold_path = root / "run/evaluation/benchmark/gold.jsonl"
    result_path = root / "run/evaluation/evaluation/result.json"
    provider_path = root / "run/authority/provider-events.json"
    transfer_path = root / "run/authority/prediction-transfer.json"
    imported = _read_json(imported_path)
    execution = _read_json(execution_path)
    result = _read_json(result_path)
    provider = _read_json(provider_path)
    transfer = _read_json(transfer_path)
    prediction_authority_path, prediction_authority, evaluation_authority_path, evaluation_authority = (
        _authority_receipts(root / "authority")
    )

    if (
        str(imported.get("status") or "") != "measured"
        or imported.get("measurement_complete") is not True
        or imported.get("failure") is not None
        or int(imported.get("baseline_exit_status") or 0) != 0
        or int(imported.get("candidate_exit_status") or 0) != 0
    ):
        raise ValueError("external HotpotQA import is not a completed measurement")
    blueprint = imported.get("blueprint")
    runner_receipt = imported.get("runner_receipt")
    if not isinstance(blueprint, dict) or not isinstance(runner_receipt, dict):
        raise ValueError("external HotpotQA import is missing blueprint or runner receipt")
    if (
        runner_receipt.get("provider") != "cpa_chatgpt"
        or runner_receipt.get("route") != "external"
        or runner_receipt.get("adapter_name") != "hotpotqa-cpa-responses-v1"
    ):
        raise ValueError("external HotpotQA runner route is not the frozen provider route")

    execution_sha = _sha256(execution_path)
    result_sha = _sha256(result_path)
    provider_sha = _sha256(provider_path)
    prediction_authority_sha = _sha256(prediction_authority_path)
    evaluation_authority_sha = _sha256(evaluation_authority_path)
    direct_declared = execution.get("artifacts", {}).get("direct", {})
    react_declared = execution.get("artifacts", {}).get("react", {})
    if not isinstance(direct_declared, dict) or not isinstance(react_declared, dict):
        raise ValueError("execution manifest is missing prediction artifact declarations")
    direct_rows, direct_calls, direct_attempts = _prediction_records(
        direct_path,
        variant="direct",
        expected_sha256=_sha(direct_declared.get("sha256"), "direct prediction"),
    )
    react_rows, react_calls, react_attempts = _prediction_records(
        react_path,
        variant="react",
        expected_sha256=_sha(react_declared.get("sha256"), "react prediction"),
    )
    if int(direct_declared.get("record_count") or 0) != 50 or int(
        react_declared.get("record_count") or 0
    ) != 50:
        raise ValueError("execution manifest record counts are invalid")
    direct_ids = tuple(str(item["task_id"]) for item in direct_rows)
    react_ids = tuple(str(item["task_id"]) for item in react_rows)
    gold_rows = _read_jsonl(gold_path)
    gold_ids = tuple(str(item.get("task_id") or item.get("id") or "") for item in gold_rows)
    workload_ids = tuple(str(item) for item in execution.get("workload_ids") or [])
    result_ids = tuple(str(item) for item in result.get("workload_ids") or [])
    if (
        len(workload_ids) != _EXPECTED_TASK_COUNT
        or len(set(workload_ids)) != _EXPECTED_TASK_COUNT
        or len(gold_ids) != _EXPECTED_TASK_COUNT
        or len(set(gold_ids)) != _EXPECTED_TASK_COUNT
        or any(not task_id for task_id in gold_ids)
        or set(workload_ids) != set(direct_ids)
        or set(workload_ids) != set(react_ids)
        or set(workload_ids) != set(gold_ids)
        or set(workload_ids) != set(result_ids)
    ):
        raise ValueError("HotpotQA workload pairing is incomplete or inconsistent")
    route = execution.get("model_route")
    usage = execution.get("usage")
    if not isinstance(route, dict) or not isinstance(usage, dict):
        raise ValueError("execution manifest is missing route or usage accounting")
    model_calls = direct_calls + react_calls
    provider_attempts = direct_attempts + react_attempts
    if (
        execution.get("status") != "completed"
        or execution.get("gold_read_during_execution") is not False
        or route.get("provider") != "cpa_chatgpt"
        or route.get("model") != _EXPECTED_MODEL
        or route.get("reasoning_effort") != _EXPECTED_REASONING
        or route.get("api_style") != "responses"
        or usage.get("usage_telemetry_complete") is not True
        or int(usage.get("model_calls") or 0) != model_calls
        or int(usage.get("provider_attempts") or 0) != provider_attempts
    ):
        raise ValueError("HotpotQA execution route or provider usage is invalid")
    events = provider.get("events")
    if (
        not isinstance(events, list)
        or int(provider.get("call_count") or 0) != model_calls
        or len(events) != model_calls
        or provider.get("expected_model") not in (None, _EXPECTED_MODEL)
        or any(
            item.get("model") != _EXPECTED_MODEL
            or int(item.get("http_status") or 0) != 200
            or str(item.get("experiment_request_sha256") or "")
            != str(execution.get("request_sha256") or "")
            for item in events
            if isinstance(item, dict)
        )
        or any(not isinstance(item, dict) for item in events)
    ):
        raise ValueError("provider gateway attestation does not match execution accounting")

    source_snapshot_sha = _sha(blueprint.get("source_snapshot_sha256"), "source snapshot")
    if (
        result.get("status") != "measured"
        or result.get("falsified") is not True
        or result.get("experiment_type") != "hotpotqa_direct_vs_capped_react"
        or result.get("request_sha256") != execution.get("request_sha256")
        or result.get("request_sha256") != source_snapshot_sha
        or result.get("execution_sha256") != execution_sha
        or result.get("hypothesis_id") != execution.get("hypothesis_id")
        or result.get("hypothesis_id") != blueprint.get("hypothesis_id")
        or result.get("hypothesis_statement") != execution.get("hypothesis_statement")
        or result.get("hypothesis_statement") != blueprint.get("hypothesis_statement")
    ):
        raise ValueError("HotpotQA evaluation is not bound to the frozen hypothesis and execution")
    metrics = result.get("metrics")
    intervals = result.get("paired_bootstrap_95_ci")
    if not isinstance(metrics, dict) or not isinstance(intervals, dict):
        raise ValueError("HotpotQA evaluation is missing metrics or uncertainty")
    baseline_f1 = _number(metrics.get("direct_answer_f1"), "direct answer F1")
    candidate_f1 = _number(metrics.get("react_answer_f1"), "ReAct answer F1")
    f1_delta = _number(metrics.get("react_answer_f1_delta"), "answer F1 delta")
    baseline_em = _number(metrics.get("direct_exact_match"), "direct exact match")
    candidate_em = _number(metrics.get("react_exact_match"), "ReAct exact match")
    em_delta = _number(metrics.get("react_exact_match_delta"), "exact match delta")
    f1_ci_raw = intervals.get("answer_f1_delta")
    em_ci_raw = intervals.get("exact_match_delta")
    if not isinstance(f1_ci_raw, dict) or not isinstance(em_ci_raw, dict):
        raise ValueError("HotpotQA evaluation confidence intervals are missing")
    f1_ci = (
        _number(f1_ci_raw.get("lower"), "answer F1 CI lower"),
        _number(f1_ci_raw.get("upper"), "answer F1 CI upper"),
    )
    em_ci = (
        _number(em_ci_raw.get("lower"), "exact match CI lower"),
        _number(em_ci_raw.get("upper"), "exact match CI upper"),
    )
    if (
        not math.isclose(candidate_f1 - baseline_f1, f1_delta, abs_tol=1e-12)
        or not math.isclose(candidate_em - baseline_em, em_delta, abs_tol=1e-12)
        or f1_delta >= 0
        or em_delta >= 0
        or f1_ci[1] >= 0
        or em_ci[1] >= 0
        or int(intervals.get("resample_count") or 0) < 1000
    ):
        raise ValueError("HotpotQA falsification result or uncertainty is inconsistent")

    _validate_authority_receipt(
        prediction_authority,
        phase="prediction_without_gold",
        expected_result_sha256=execution_sha,
    )
    _validate_authority_receipt(
        evaluation_authority,
        phase="evaluation_without_model_provider",
        expected_result_sha256=result_sha,
    )
    if (
        transfer.get("schema_version") != "hotpotqa-prediction-transfer/v1"
        or transfer.get("execution_manifest_sha256") != execution_sha
        or transfer.get("prediction_authority_receipt_sha256") != prediction_authority_sha
    ):
        raise ValueError("prediction-to-evaluator transfer receipt is invalid")
    try:
        physical = json.loads(str(runner_receipt.get("physical_execution_id") or ""))
    except json.JSONDecodeError as exc:
        raise ValueError("external runner receipt has no physical authority identity") from exc
    if (
        not isinstance(physical, dict)
        or physical.get("authority_trust_class") != "production_root"
        or physical.get("execution_sha256") != execution_sha
        or physical.get("evaluation_sha256") != result_sha
        or physical.get("prediction_authority_sha256") != prediction_authority_sha
        or physical.get("evaluation_authority_sha256") != evaluation_authority_sha
        or _sha(physical.get("provider_attestation_sha256"), "provider attestation")
        != _sha(prediction_authority.get("provider_attestation_sha256"), "prediction provider attestation")
    ):
        raise ValueError("external runner receipt is not bound to production authority artifacts")

    imported_hashes = {
        str(item.get("content_sha256") or "")
        for item in imported.get("artifacts") or []
        if isinstance(item, dict)
    }
    required_imported_hashes = {
        execution_sha,
        _sha256(direct_path),
        _sha256(react_path),
        result_sha,
        provider_sha,
        prediction_authority_sha,
        evaluation_authority_sha,
    }
    if not required_imported_hashes <= imported_hashes:
        raise ValueError("imported run omits one or more authority-bound artifacts")
    source_evidence_ids = tuple(
        dict.fromkeys(str(item).strip() for item in blueprint.get("evidence_ids") or [] if str(item).strip())
    )
    if not source_evidence_ids:
        raise ValueError("external HotpotQA blueprint has no source evidence")
    artifact_paths = {
        "operator/imported-run.json": imported_path,
        "run/evaluation/execution/manifest.json": execution_path,
        "run/evaluation/execution/direct.jsonl": direct_path,
        "run/evaluation/execution/react.jsonl": react_path,
        "run/evaluation/benchmark/gold.jsonl": gold_path,
        "run/evaluation/evaluation/result.json": result_path,
        "run/authority/provider-events.json": provider_path,
        "run/authority/prediction-transfer.json": transfer_path,
        f"authority/{prediction_authority_path.name}": prediction_authority_path,
        f"authority/{evaluation_authority_path.name}": evaluation_authority_path,
    }
    artifact_hashes = tuple(
        sorted((relative, _sha256(path)) for relative, path in artifact_paths.items())
    )
    verification_manifest = {
        "schema_version": 1,
        "source": _SOURCE,
        "external_run_id": str(imported.get("run_id") or ""),
        "external_topic_id": str(execution.get("topic_id") or ""),
        "hypothesis_id": str(result.get("hypothesis_id") or ""),
        "source_snapshot_sha256": source_snapshot_sha,
        "source_evidence_ids": list(source_evidence_ids),
        "workload_ids": list(workload_ids),
        "model": _EXPECTED_MODEL,
        "reasoning_effort": _EXPECTED_REASONING,
        "model_calls": model_calls,
        "provider_attempts": provider_attempts,
        "artifact_hashes": dict(artifact_hashes),
        "decision_type": "revert_recommended",
    }
    return VerifiedHotpotQAImport(
        bundle_dir=root,
        external_run_id=str(imported.get("run_id") or ""),
        external_topic_id=str(execution.get("topic_id") or ""),
        hypothesis_id=str(result.get("hypothesis_id") or ""),
        hypothesis_statement=str(result.get("hypothesis_statement") or ""),
        falsification_rule=str(result.get("falsification_rule") or ""),
        source_snapshot_id=str(blueprint.get("source_snapshot_id") or ""),
        source_snapshot_sha256=source_snapshot_sha,
        source_evidence_ids=source_evidence_ids,
        baseline_f1=baseline_f1,
        candidate_f1=candidate_f1,
        f1_delta=f1_delta,
        baseline_exact_match=baseline_em,
        candidate_exact_match=candidate_em,
        exact_match_delta=em_delta,
        answer_f1_ci=f1_ci,
        exact_match_ci=em_ci,
        workload_ids=workload_ids,
        model_calls=model_calls,
        provider_attempts=provider_attempts,
        artifact_hashes=artifact_hashes,
        verification_manifest_sha256=hashlib.sha256(
            _canonical_json(verification_manifest).encode("utf-8")
        ).hexdigest(),
    )


def _validate_projection_evidence(
    conn: sqlite3.Connection,
    *,
    verified: VerifiedHotpotQAImport,
    dossier_id: str,
    evidence_map: dict[str, list[str]],
) -> tuple[str, ...]:
    if set(evidence_map) != set(verified.source_evidence_ids):
        raise ValueError("external-to-dossier evidence map is incomplete")
    resolved: list[str] = []
    for source_id in verified.source_evidence_ids:
        expert = conn.execute(
            "SELECT source_url FROM expert_corpus_documents WHERE id=?",
            (source_id,),
        ).fetchone()
        if expert is None:
            raise ValueError(f"external source evidence is missing: {source_id}")
        expected_url = _canonical_url(expert[0])
        mapped = [str(item) for item in evidence_map.get(source_id) or [] if str(item).strip()]
        if not mapped:
            raise ValueError(f"external source evidence is not mapped: {source_id}")
        for evidence_id in mapped:
            row = conn.execute(
                """
                SELECT de.dossier_id, sd.source_url
                FROM dossier_evidence de
                JOIN source_documents sd ON sd.id=de.source_document_id
                WHERE de.evidence_id=?
                """,
                (evidence_id,),
            ).fetchone()
            if row is None or str(row[0]) != dossier_id:
                raise ValueError(f"mapped dossier evidence is unresolved: {evidence_id}")
            if _canonical_url(row[1]) != expected_url:
                raise ValueError(f"mapped dossier evidence has the wrong source: {evidence_id}")
            resolved.append(evidence_id)
    return tuple(dict.fromkeys(resolved))


def project_verified_external_sources_to_topic(
    conn: sqlite3.Connection,
    *,
    verified: VerifiedHotpotQAImport,
    topic_id: str,
    contract_run_id: str,
) -> dict[str, Any]:
    """Project authority-bound experiment sources into canonical topic evidence."""

    current = verify_hotpotqa_external_bundle(verified.bundle_dir)
    if current.verification_manifest_sha256 != verified.verification_manifest_sha256:
        raise ValueError("verified external bundle changed before source projection")
    conn.row_factory = sqlite3.Row
    if conn.execute(
        "SELECT 1 FROM research_topics WHERE id=?", (topic_id,)
    ).fetchone() is None:
        raise KeyError(f"research topic not found: {topic_id}")

    source_documents: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        """
        SELECT id, normalized_event_id, source_url, privacy_scope
        FROM source_documents
        WHERE source_url IS NOT NULL AND source_url != ''
        """
    ).fetchall():
        source_documents.setdefault(_canonical_url(row["source_url"]), []).append(row)

    projections: list[dict[str, Any]] = []
    selected_document_ids: set[str] = set()
    selected_chunk_ids: set[str] = set()
    for source_evidence_id in verified.source_evidence_ids:
        expert = conn.execute(
            "SELECT source_url FROM expert_corpus_documents WHERE id=?",
            (source_evidence_id,),
        ).fetchone()
        if expert is None:
            raise ValueError(f"external source evidence is missing: {source_evidence_id}")
        source_url = str(expert["source_url"] or "")
        candidates = source_documents.get(_canonical_url(source_url), [])
        chunked: list[tuple[sqlite3.Row, list[str]]] = []
        for document in candidates:
            chunk_ids = [
                str(row[0])
                for row in conn.execute(
                    "SELECT id FROM document_chunks WHERE document_id=? ORDER BY chunk_index, id",
                    (str(document["id"]),),
                ).fetchall()
            ]
            if chunk_ids:
                chunked.append((document, chunk_ids))
        if len(chunked) != 1:
            raise ValueError(
                "verified external source has no chunked source document"
                if not chunked
                else "verified external source resolves to multiple chunked source documents"
            )
        document, chunk_ids = chunked[0]
        document_id = str(document["id"])
        selected_document_ids.add(document_id)
        selected_chunk_ids.update(chunk_ids)
        projections.append(
            {
                "source_evidence_id": source_evidence_id,
                "source_url": source_url,
                "document_id": document_id,
                "normalized_event_id": str(document["normalized_event_id"] or ""),
                "privacy_scope": str(document["privacy_scope"] or "public"),
                "chunk_ids": chunk_ids,
            }
        )

    now = utc_now()
    inserted = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        for projection in projections:
            evidence_id = "verified_external_topic_" + hashlib.sha256(
                (
                    f"{topic_id}\0{projection['source_evidence_id']}"
                ).encode("utf-8")
            ).hexdigest()[:24]
            existed = conn.execute(
                "SELECT 1 FROM topic_evidence WHERE id=?", (evidence_id,)
            ).fetchone() is not None
            raw = {
                "projection": _SOURCE,
                "contract_run_id": contract_run_id,
                "expert_corpus_document_id": projection["source_evidence_id"],
                "source_document_id": projection["document_id"],
                "selected_chunk_ids": projection["chunk_ids"],
                "verification_manifest_sha256": verified.verification_manifest_sha256,
            }
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
                   strength, layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'verified_external_source_document', ?, NULL, ?, 100,
                        'fact', ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  ref_id=excluded.ref_id,
                  evidence_url=excluded.evidence_url,
                  strength=excluded.strength,
                  layer=excluded.layer,
                  privacy_level=excluded.privacy_level,
                  raw_json=excluded.raw_json
                """,
                (
                    evidence_id,
                    topic_id,
                    projection["normalized_event_id"] or projection["document_id"],
                    projection["source_url"],
                    projection["privacy_scope"],
                    now,
                    _canonical_json(raw),
                ),
            )
            if not existed:
                inserted += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "status": "pass",
        "topic_id": topic_id,
        "contract_run_id": contract_run_id,
        "source_evidence_count": len(verified.source_evidence_ids),
        "source_document_count": len(selected_document_ids),
        "source_chunk_count": len(selected_chunk_ids),
        "projected_document_count": inserted,
        "verification_manifest_sha256": verified.verification_manifest_sha256,
    }


def persist_verified_hotpotqa_import(
    conn: sqlite3.Connection,
    *,
    verified: VerifiedHotpotQAImport,
    topic_id: str,
    contract_run_id: str,
    dossier_id: str,
    dossier_snapshot_id: str,
    dossier_snapshot_sha256: str,
    evidence_map: dict[str, list[str]],
) -> dict[str, Any]:
    current = verify_hotpotqa_external_bundle(verified.bundle_dir)
    if current.verification_manifest_sha256 != verified.verification_manifest_sha256:
        raise ValueError("verified external bundle changed before persistence")
    conn.row_factory = sqlite3.Row
    dossier = conn.execute(
        "SELECT primary_topic_id FROM research_dossiers WHERE id=?", (dossier_id,)
    ).fetchone()
    snapshot = conn.execute(
        """
        SELECT dossier_id, content_sha256, snapshot_json
        FROM dossier_snapshots WHERE id=?
        """,
        (dossier_snapshot_id,),
    ).fetchone()
    if dossier is None or str(dossier["primary_topic_id"] or "") != topic_id:
        raise ValueError("projection dossier is not bound to the target topic")
    if (
        snapshot is None
        or str(snapshot["dossier_id"]) != dossier_id
        or str(snapshot["content_sha256"]) != dossier_snapshot_sha256
        or hashlib.sha256(
            _canonical_json(json.loads(str(snapshot["snapshot_json"]))).encode("utf-8")
        ).hexdigest()
        != dossier_snapshot_sha256
    ):
        raise ValueError("projection dossier snapshot is missing or invalid")
    evidence_ids = _validate_projection_evidence(
        conn,
        verified=verified,
        dossier_id=dossier_id,
        evidence_map=evidence_map,
    )
    existing = conn.execute(
        "SELECT id FROM experiment_runs WHERE id=?", (verified.external_run_id,)
    ).fetchone()
    if existing is not None:
        persisted = verify_persisted_hotpotqa_import(conn, verified.external_run_id)
        if persisted["verification_manifest_sha256"] != verified.verification_manifest_sha256:
            raise ValueError("external experiment run identity collides with another import")
        return {**persisted, "replayed": True}

    now = utc_now()
    metric = {
        "measurement_class": _MEASUREMENT_CLASS,
        "metric_name": "answer_f1",
        "baseline_score": verified.baseline_f1,
        "candidate_score": verified.candidate_f1,
        "delta": verified.f1_delta,
        "passed_threshold": False,
        "run_id": contract_run_id,
        "topic_id": topic_id,
        "evidence_ids": list(evidence_ids),
        "paired_bootstrap_95_ci": {
            "lower": verified.answer_f1_ci[0],
            "upper": verified.answer_f1_ci[1],
        },
        "secondary_metrics": {
            "exact_match": {
                "baseline_score": verified.baseline_exact_match,
                "candidate_score": verified.candidate_exact_match,
                "delta": verified.exact_match_delta,
                "paired_bootstrap_95_ci": {
                    "lower": verified.exact_match_ci[0],
                    "upper": verified.exact_match_ci[1],
                },
            }
        },
    }
    projection = {
        "schema_version": 1,
        "source": _SOURCE,
        "measurement_class": _MEASUREMENT_CLASS,
        "research_outcome_qualified": True,
        "external_run_id": verified.external_run_id,
        "external_topic_id": verified.external_topic_id,
        "bundle_dir": str(verified.bundle_dir),
        "verification_manifest_sha256": verified.verification_manifest_sha256,
        "artifact_hashes": dict(verified.artifact_hashes),
        "external_source_snapshot": {
            "id": verified.source_snapshot_id,
            "sha256": verified.source_snapshot_sha256,
            "relation": "execution_source_snapshot",
        },
        "local_dossier_snapshot": {
            "id": dossier_snapshot_id,
            "sha256": dossier_snapshot_sha256,
            "relation": "post_hoc_evidence_projection_not_execution_source",
        },
        "external_evidence_map": evidence_map,
        "contract_run_ids": [contract_run_id],
        "verified_at": now,
    }
    plan = {
        "measurement_class": _MEASUREMENT_CLASS,
        "hypothesis_id": verified.hypothesis_id,
        "hypothesis_statement": verified.hypothesis_statement,
        "falsification_criteria": verified.falsification_rule,
        "evidence_ids": list(evidence_ids),
        "dataset": "Frozen HotpotQA dev distractor, 50 paired tasks",
        "baseline": "same-model direct answer",
        "candidate": "same-model capped ReAct with local evidence search",
        "metric": "answer_f1 with exact_match secondary",
        "external_projection": projection,
    }
    raw = {
        "source": _SOURCE,
        "measurement_class": _MEASUREMENT_CLASS,
        "research_outcome_qualified": True,
        "evidence_ids": list(evidence_ids),
        "verified_external_import": projection,
    }
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES (?, ?, NULL, ?, 'executed_failed', 'verified_external_hotpotqa',
                    ?, ?, ?, ?, ?)
            """,
            (
                verified.external_run_id,
                contract_run_id,
                topic_id,
                "Direct versus capped ReAct on frozen HotpotQA",
                _canonical_json(plan),
                now,
                now,
                _canonical_json(raw),
            ),
        )
        for relative, digest in verified.artifact_hashes:
            path = verified.bundle_dir / relative
            artifact_id = "external_artifact_" + hashlib.sha256(
                f"{verified.external_run_id}\0{relative}\0{digest}".encode("utf-8")
            ).hexdigest()[:32]
            conn.execute(
                """
                INSERT INTO experiment_artifacts
                  (id, experiment_run_id, artifact_type, uri, content_sha256,
                   raw_json, created_at)
                VALUES (?, ?, 'verified_external_artifact', ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    verified.external_run_id,
                    str(path),
                    digest,
                    _canonical_json({"relative_path": relative, "source": _SOURCE}),
                    now,
                ),
            )
        conn.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
            VALUES (?, ?, 'failed', ?, ?, ?, ?)
            """,
            (
                "verified_external_evaluation_"
                + hashlib.sha256(verified.external_run_id.encode("utf-8")).hexdigest()[:24],
                verified.external_run_id,
                _canonical_json(metric),
                "The frozen same-model capped ReAct candidate underperformed direct answering; the hypothesis was falsified.",
                _canonical_json(
                    {
                        "source": _SOURCE,
                        "measurement_class": _MEASUREMENT_CLASS,
                        "research_outcome_qualified": True,
                        "run_id": contract_run_id,
                        "topic_id": topic_id,
                        "evidence_ids": list(evidence_ids),
                        "verification_manifest_sha256": verified.verification_manifest_sha256,
                    }
                ),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO experiment_decisions
              (id, experiment_run_id, topic_id, decision_type, status, metric_json,
               rationale, proposal_uri, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, 'revert_recommended', 'recorded', ?, ?, NULL, ?, ?, ?)
            """,
            (
                "verified_external_decision_"
                + hashlib.sha256(verified.external_run_id.encode("utf-8")).hexdigest()[:24],
                verified.external_run_id,
                topic_id,
                _canonical_json(metric),
                "Both paired answer F1 and exact match deltas are negative with 95% intervals below zero.",
                _canonical_json(
                    {
                        "schema_version": 1,
                        "source": _SOURCE,
                        "decision": "revert_recommended",
                        "falsification_result": "hypothesis_falsified",
                        "verification_manifest_sha256": verified.verification_manifest_sha256,
                    }
                ),
                now,
                now,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "status": "pass",
        "replayed": False,
        "experiment_run_id": verified.external_run_id,
        "contract_run_id": contract_run_id,
        "topic_id": topic_id,
        "dossier_id": dossier_id,
        "measurement_class": _MEASUREMENT_CLASS,
        "decision_type": verified.decision_type,
        "evidence_ids": list(evidence_ids),
        "verification_manifest_sha256": verified.verification_manifest_sha256,
    }


def verify_persisted_hotpotqa_import(
    conn: sqlite3.Connection,
    experiment_run_id: str,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT er.run_id, er.topic_id, er.status, er.plan_json, er.raw_json,
               re.status AS evaluation_status, re.metric_json,
               re.raw_json AS evaluation_raw_json,
               ed.decision_type, ed.status AS decision_status
        FROM experiment_runs er
        JOIN result_evaluations re ON re.experiment_run_id=er.id
        JOIN experiment_decisions ed ON ed.experiment_run_id=er.id
        WHERE er.id=?
        """,
        (experiment_run_id,),
    ).fetchone()
    if row is None:
        raise ValueError("persisted verified external experiment is incomplete")
    raw = json.loads(str(row["raw_json"]))
    evaluation_raw = json.loads(str(row["evaluation_raw_json"]))
    metric = json.loads(str(row["metric_json"]))
    projection = raw.get("verified_external_import")
    if not isinstance(projection, dict):
        raise ValueError("persisted experiment has no verified external projection")
    verified = verify_hotpotqa_external_bundle(Path(str(projection.get("bundle_dir") or "")))
    local_snapshot = projection.get("local_dossier_snapshot")
    if not isinstance(local_snapshot, dict):
        raise ValueError("persisted external projection has no local dossier snapshot")
    snapshot = conn.execute(
        "SELECT content_sha256 FROM dossier_snapshots WHERE id=?",
        (str(local_snapshot.get("id") or ""),),
    ).fetchone()
    expected_evidence = tuple(str(item) for item in raw.get("evidence_ids") or [])
    if (
        row["status"] != "executed_failed"
        or row["evaluation_status"] != "failed"
        or row["decision_type"] != "revert_recommended"
        or row["decision_status"] != "recorded"
        or raw.get("source") != _SOURCE
        or raw.get("measurement_class") != _MEASUREMENT_CLASS
        or evaluation_raw.get("source") != _SOURCE
        or evaluation_raw.get("measurement_class") != _MEASUREMENT_CLASS
        or metric.get("measurement_class") != _MEASUREMENT_CLASS
        or metric.get("run_id") != row["run_id"]
        or metric.get("topic_id") != row["topic_id"]
        or tuple(metric.get("evidence_ids") or []) != expected_evidence
        or projection.get("verification_manifest_sha256")
        != verified.verification_manifest_sha256
        or dict(verified.artifact_hashes) != projection.get("artifact_hashes")
        or snapshot is None
        or str(snapshot[0]) != str(local_snapshot.get("sha256") or "")
        or not expected_evidence
    ):
        raise ValueError("persisted verified external experiment binding is invalid")
    for evidence_id in expected_evidence:
        if conn.execute(
            "SELECT 1 FROM dossier_evidence WHERE evidence_id=?", (evidence_id,)
        ).fetchone() is None:
            raise ValueError(f"persisted external evidence is unresolved: {evidence_id}")
    return {
        "status": "pass",
        "experiment_run_id": experiment_run_id,
        "contract_run_id": str(row["run_id"]),
        "topic_id": str(row["topic_id"]),
        "measurement_class": _MEASUREMENT_CLASS,
        "decision_type": "revert_recommended",
        "evidence_ids": list(expected_evidence),
        "verification_manifest_sha256": verified.verification_manifest_sha256,
    }


def is_verified_external_hotpotqa_import(
    conn: sqlite3.Connection,
    experiment_run_id: str,
) -> bool:
    try:
        verify_persisted_hotpotqa_import(conn, experiment_run_id)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False
    return True
