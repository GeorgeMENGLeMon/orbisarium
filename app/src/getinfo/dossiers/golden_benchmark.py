from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from getinfo.dossiers.golden_artifact_package import (
    semantic_projection,
    semantic_visibility_tokens,
)
from getinfo.experiments.verified_external_import import (
    is_verified_external_hotpotqa_import,
)


_GOLDEN_COMPONENT_TYPES = {
    "golden_experiment_result",
    "golden_formal_review",
    "golden_investigation_round",
    "golden_model_receipt",
    "golden_operator_analysis",
    "golden_output_view",
    "golden_paper_atlas",
    "golden_privacy_review",
    "golden_research_action",
    "golden_visual_review",
}

_SEMANTIC_PROJECTION_PATTERN = re.compile(
    r"<!--\s*getinfo-semantic-projection\s*\n(?P<payload>.*?)\n\s*-->",
    re.DOTALL,
)
_SECRET_PATTERNS = (
    re.compile(r"(?i)authorization\s*:\s*bearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)(?:api[_-]?key|password|secret|token)\s*[=:]\s*[\"']?[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
)
_RUNTIME_RECEIPT_PRODUCER = "getinfo.golden_runtime.v1"


@dataclass(frozen=True)
class GoldenDossierCase:
    id: str
    title: str
    paper_centered: bool
    minimum_independent_source_families: int
    minimum_full_documents: int
    minimum_question_tree_depth: int
    minimum_positive_evidence_gain_rounds: int
    minimum_falsifiable_hypotheses: int
    minimum_grounded_operator_contributions: int
    minimum_materialized_research_actions: int
    minimum_measured_experiments: int
    minimum_forecasts_with_falsifier: int
    minimum_paper_atlas_evidence_coverage: float
    minimum_paper_atlas_resolved_nodes: int
    minimum_paper_atlas_resolved_edges: int
    minimum_formal_review_rounds: int
    required_research_branches: tuple[str, ...]
    minimum_branch_documents: int
    minimum_branch_chunks: int
    required_model_stages: tuple[str, ...]
    requires_neutral_baseline: bool
    required_output_views: tuple[str, ...]


@dataclass(frozen=True)
class GoldenDossierEvaluation:
    evaluator_version: str
    evaluation_id: str
    manifest_sha256: str
    manifest_mode: str
    manifest_origin: str
    dossier_snapshot_id: str
    case_id: str
    dossier_id: str
    status: str
    conformance_status: str
    live_acceptance: bool
    independent_source_families: int
    full_document_count: int
    question_tree_depth: int
    positive_evidence_gain_round_count: int
    falsifiable_hypothesis_count: int
    grounded_operator_contribution_count: int
    neutral_baseline_present: bool
    required_model_stage_status: str
    materialized_research_action_count: int
    measured_experiment_count: int
    forecast_with_falsifier_count: int
    paper_atlas_evidence_coverage: float
    paper_atlas_resolved_node_count: int
    paper_atlas_resolved_edge_count: int
    formal_artifact_review_rounds: int
    required_research_branch_count: int
    covered_research_branch_count: int
    research_branch_coverage_status: str
    critical_visual_blocker_count: int
    critical_privacy_blocker_count: int
    synthetic_fallback_count: int
    output_parity_status: str
    blockers: tuple[str, ...]
    live_readiness_blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["blockers"] = list(self.blockers)
        return payload


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _items(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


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


def _row_dict(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    try:
        return dict(row)
    except (TypeError, ValueError):
        return {}


def _explicit_source_family(*payloads: dict[str, Any]) -> str:
    for payload in payloads:
        provenance = _mapping(payload.get("provenance"))
        source = _mapping(payload.get("source"))
        candidate_raw = _mapping(payload.get("candidate_raw"))
        source_universe = _mapping(payload.get("source_universe"))
        for candidate in (
            payload.get("source_family"),
            provenance.get("source_family"),
            source.get("family"),
            candidate_raw.get("source_family"),
            candidate_raw.get("family_id"),
            source_universe.get("source_family"),
            source_universe.get("family_id"),
        ):
            value = str(candidate or "").strip()
            if value:
                return value
    return ""


def _decision_name(value: Any) -> str:
    decision = str(value or "").strip().lower()
    if decision in {"keep", "keep_proposal", "promote", "promote_proposal"}:
        return "keep"
    if decision in {"revert", "revert_recommended", "reject", "blocked_rejected"}:
        return "revert"
    if decision in {"needs_review", "inconclusive"}:
        return "inconclusive"
    return "proposal"


def _local_artifact_path(uri: Any) -> Path | None:
    value = str(uri or "").strip()
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme == "file":
        return Path(unquote(parsed.path))
    if parsed.scheme:
        return None
    return Path(value).expanduser()


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _semantic_projection_sha256(value: Any) -> str:
    if not isinstance(value, (dict, list)):
        return ""
    return _sha256_bytes(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )


def _canonical_sha256(value: Any) -> str:
    return _sha256_bytes(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _integrity_key() -> bytes | None:
    raw = os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY", "").strip()
    if not raw:
        return None
    try:
        value = bytes.fromhex(raw)
    except ValueError:
        value = raw.encode("utf-8")
    return value if len(value) >= 32 else None


def _receipt_integrity_verified(receipt: dict[str, Any], *, key: bytes | None) -> bool:
    if key is None:
        return False
    integrity = _mapping(receipt.get("integrity"))
    signature = str(integrity.get("signature") or "").strip()
    if integrity.get("algorithm") != "hmac-sha256" or not signature:
        return False
    unsigned = {name: value for name, value in receipt.items() if name != "integrity"}
    expected = hmac.new(
        key,
        _canonical_json(unsigned).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(signature, expected)


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item) for item in value if str(item).strip()]


def _extract_semantic_projection(content: bytes) -> dict[str, Any] | list[Any] | None:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        document = None
    if isinstance(document, dict):
        projection = document.get("getinfo_semantic_projection")
        if isinstance(projection, (dict, list)):
            return projection
    match = _SEMANTIC_PROJECTION_PATTERN.search(text)
    if match is None:
        return None
    try:
        projection = json.loads(match.group("payload"))
    except json.JSONDecodeError:
        return None
    return projection if isinstance(projection, (dict, list)) else None


def _missing_visible_semantics(
    content: bytes,
    projection: dict[str, Any] | list[Any] | None,
) -> list[str]:
    if not isinstance(projection, dict):
        return ["semantic_projection_missing"]
    text = content.decode("utf-8", errors="ignore")
    text = _SEMANTIC_PROJECTION_PATTERN.sub("", text)
    normalized = " ".join(html.unescape(text).split())
    missing: list[str] = []
    for token in semantic_visibility_tokens(projection):
        if " ".join(token.split()) not in normalized:
            missing.append(token)
    return missing


def _secret_findings(content: bytes) -> list[str]:
    text = content.decode("utf-8", errors="ignore")
    return [f"secret_pattern_{index}" for index, pattern in enumerate(_SECRET_PATTERNS, 1) if pattern.search(text)]


def _normalize_component_payload(artifact_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Return only fields that a Golden evaluation is allowed to consume."""

    if artifact_type == "golden_investigation_round":
        return {
            "round": int(payload.get("round") or 0),
            "status": str(payload.get("status") or ""),
            "evidence_gain": float(payload.get("evidence_gain") or 0),
            "new_evidence_ids": _string_list(payload.get("new_evidence_ids")),
        }
    if artifact_type == "golden_operator_analysis":
        baseline = _mapping(payload.get("neutral_baseline"))
        contributions = []
        for item in _items(payload.get("contributions")):
            contributions.append(
                {
                    "lens_id": str(item.get("lens_id") or ""),
                    "status": str(item.get("status") or ""),
                    "expert_corpus_chunk_ids": _string_list(item.get("expert_corpus_chunk_ids")),
                    "evidence_ids": _string_list(item.get("evidence_ids")),
                }
            )
        debate = _mapping(payload.get("debate"))
        return {
            "neutral_baseline": {
                "status": str(baseline.get("status") or ""),
                "evidence_ids": _string_list(baseline.get("evidence_ids")),
            },
            "contributions": contributions,
            "debate": {
                "status": str(debate.get("status") or ""),
                "evidence_ids": _string_list(debate.get("evidence_ids")),
            },
        }
    if artifact_type == "golden_model_receipt":
        return {
            "stage": str(payload.get("stage") or ""),
            "status": str(payload.get("status") or ""),
            "provider": str(payload.get("provider") or ""),
            "receipt_id": str(payload.get("receipt_id") or ""),
        }
    if artifact_type == "golden_paper_atlas":
        return {
            "factual_node_count": int(payload.get("factual_node_count") or 0),
            "evidence_resolved_node_count": int(payload.get("evidence_resolved_node_count") or 0),
            "factual_edge_count": int(payload.get("factual_edge_count") or 0),
            "evidence_resolved_edge_count": int(
                payload.get("evidence_resolved_edge_count") or 0
            ),
        }
    if artifact_type in {"golden_formal_review", "golden_visual_review"}:
        return {
            "round": int(payload.get("round") or 0),
            "status": str(payload.get("status") or ""),
            "critical_blockers": _string_list(payload.get("critical_blockers")),
        }
    if artifact_type == "golden_privacy_review":
        return {
            "public_private_leak_count": int(payload.get("public_private_leak_count") or 0),
            "critical_blockers": _string_list(payload.get("critical_blockers")),
        }
    if artifact_type == "golden_research_action":
        artifacts = [
            {
                "path": str(item.get("path") or ""),
                "content_sha256": str(item.get("content_sha256") or ""),
            }
            for item in _items(payload.get("artifacts"))
        ]
        return {
            "id": str(payload.get("id") or ""),
            "status": str(payload.get("status") or ""),
            "action_type": str(payload.get("action_type") or ""),
            "artifacts": artifacts,
            "evidence_ids": _string_list(payload.get("evidence_ids")),
        }
    if artifact_type == "golden_experiment_result":
        baseline = _mapping(payload.get("baseline"))
        metric = _mapping(payload.get("metric"))
        return {
            "id": str(payload.get("id") or ""),
            "status": str(payload.get("status") or ""),
            "measurement_class": str(payload.get("measurement_class") or ""),
            "run_id": str(payload.get("run_id") or ""),
            "topic_id": str(payload.get("topic_id") or ""),
            "baseline": {"name": str(baseline.get("name") or ""), "value": baseline.get("value")},
            "metric": {"name": str(metric.get("name") or ""), "value": metric.get("value")},
            "decision": _decision_name(payload.get("decision")),
            "evidence_ids": _string_list(payload.get("evidence_ids")),
        }
    if artifact_type == "golden_output_view":
        return {
            "view": str(payload.get("view") or ""),
            "artifact_path": str(payload.get("artifact_path") or ""),
            "content_sha256": str(payload.get("content_sha256") or ""),
            "privacy_scope": str(payload.get("privacy_scope") or "private"),
        }
    return {}


def _merge_verified_component_receipts(
    conn: Any,
    manifest: dict[str, Any],
    *,
    dossier_id: str,
    case_id: str,
    snapshot_sha256: str,
    golden_run_id: str | None,
    private_evidence_ids: set[str],
) -> list[str]:
    if not snapshot_sha256 or not golden_run_id:
        return []
    placeholders = ",".join("?" for _ in _GOLDEN_COMPONENT_TYPES)
    rows = conn.execute(
        f"""
        SELECT id, run_id, artifact_type, uri, content_sha256, created_at, raw_json
        FROM artifacts
        WHERE artifact_type IN ({placeholders}) AND run_id=?
        ORDER BY created_at ASC, id ASC
        """,
        (*tuple(sorted(_GOLDEN_COMPONENT_TYPES)), golden_run_id),
    ).fetchall()
    blockers: list[str] = []
    component_payloads: dict[str, list[dict[str, Any]]] = {
        artifact_type: [] for artifact_type in _GOLDEN_COMPONENT_TYPES
    }
    dossier_row = conn.execute(
        "SELECT primary_topic_id FROM research_dossiers WHERE id=?",
        (dossier_id,),
    ).fetchone()
    dossier_topic_id = str(dossier_row[0] or "") if dossier_row is not None else ""
    allowed_evidence_ids = {
        str(item.get("id") or "")
        for item in _items(manifest.get("evidence"))
        if str(item.get("id") or "")
    }
    integrity_key = _integrity_key()
    for raw_row in rows:
        row = _row_dict(raw_row)
        artifact_id = str(row.get("id") or "")
        receipt_path = _local_artifact_path(row.get("uri"))
        if receipt_path is None or not receipt_path.is_file():
            blockers.append(f"component_artifact_unverified:{artifact_id}")
            continue
        try:
            receipt_bytes = receipt_path.read_bytes()
            receipt = json.loads(receipt_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            blockers.append(f"component_artifact_unverified:{artifact_id}")
            continue
        if not isinstance(receipt, dict):
            continue
        artifact_type = str(row.get("artifact_type") or "")
        artifact_metadata = _loads(row.get("raw_json"))
        if (
            artifact_metadata.get("producer") != "golden_runtime"
            or receipt.get("producer") != _RUNTIME_RECEIPT_PRODUCER
            or receipt.get("artifact_type") != artifact_type
            or not _receipt_integrity_verified(receipt, key=integrity_key)
        ):
            blockers.append(f"component_integrity_unverified:{artifact_id}")
            continue
        if (
            str(receipt.get("dossier_id") or "") != dossier_id
            or str(receipt.get("case_id") or "") != case_id
            or str(receipt.get("dossier_snapshot_sha256") or "") != snapshot_sha256
            or str(receipt.get("run_id") or "") != golden_run_id
            or str(row.get("run_id") or "") != golden_run_id
        ):
            continue
        expected_receipt_hash = str(row.get("content_sha256") or "").strip()
        if not expected_receipt_hash or _sha256_bytes(receipt_bytes) != expected_receipt_hash:
            blockers.append(f"component_artifact_unverified:{artifact_id}")
            continue
        payload = _mapping(receipt.get("payload"))
        if not payload:
            blockers.append(f"component_artifact_unverified:{artifact_id}")
            continue
        verified_payload = _normalize_component_payload(artifact_type, payload)
        if not verified_payload:
            blockers.append(f"component_artifact_unverified:{artifact_id}")
            continue
        if artifact_type == "golden_output_view":
            output_path = _local_artifact_path(verified_payload.get("artifact_path"))
            expected_output_hash = str(verified_payload.get("content_sha256") or "").strip()
            output_bytes = output_path.read_bytes() if output_path is not None and output_path.is_file() else b""
            projection = _extract_semantic_projection(output_bytes)
            semantic_hash = _semantic_projection_sha256(projection)
            missing_visible_semantics = _missing_visible_semantics(
                output_bytes,
                projection,
            )
            if (
                output_path is None
                or not output_path.is_file()
                or not expected_output_hash
                or _sha256_bytes(output_bytes) != expected_output_hash
                or not semantic_hash
            ):
                blockers.append(f"component_artifact_unverified:{artifact_id}")
                continue
            privacy_findings = _secret_findings(output_bytes)
            if str(verified_payload.get("privacy_scope") or "") == "public":
                text = output_bytes.decode("utf-8", errors="ignore")
                privacy_findings.extend(
                    f"private_evidence_exposed:{evidence_id}"
                    for evidence_id in private_evidence_ids
                    if evidence_id and evidence_id in text
                )
            verified_payload = {
                **verified_payload,
                "artifact_path": str(output_path),
                "content_sha256": expected_output_hash,
                "semantic_hash": semantic_hash,
                "semantic_source_ids": _string_list(_mapping(projection).get("source_ids")),
                "visible_semantics_verified": not missing_visible_semantics,
                "missing_visible_semantics": missing_visible_semantics[:20],
                "privacy_findings": sorted(set(privacy_findings)),
                "verified": True,
            }
            if missing_visible_semantics:
                blockers.append(
                    f"output_visible_semantics_unverified:{verified_payload.get('view') or artifact_id}"
                )
        elif artifact_type == "golden_research_action":
            action_row = _row_dict(
                conn.execute(
                    """
                    SELECT status, action_type, action_json
                    FROM research_action_items
                    WHERE id=? AND cycle_id=? AND topic_id=?
                    """,
                    (
                        str(verified_payload.get("id") or ""),
                        golden_run_id,
                        dossier_topic_id,
                    ),
                ).fetchone()
            )
            action_raw = _loads(action_row.get("action_json"))
            expected_evidence = set(_string_list(action_raw.get("evidence_ids")))
            received_evidence = set(_string_list(verified_payload.get("evidence_ids")))
            verified_artifact_paths: list[str] = []
            for artifact in _items(verified_payload.get("artifacts")):
                path = _local_artifact_path(artifact.get("path"))
                expected_hash = str(artifact.get("content_sha256") or "")
                if path is None or not path.is_file() or not expected_hash:
                    continue
                if _sha256_bytes(path.read_bytes()) == expected_hash:
                    verified_artifact_paths.append(str(path))
            if (
                not action_row
                or str(action_row.get("status") or "") != "completed_validated"
                or str(verified_payload.get("status") or "") != "completed"
                or str(verified_payload.get("action_type") or "")
                != str(action_raw.get("action_kind") or action_row.get("action_type") or "")
                or not received_evidence
                or received_evidence != expected_evidence
                or not received_evidence.issubset(allowed_evidence_ids)
                or not verified_artifact_paths
            ):
                blockers.append(f"component_artifact_unverified:{artifact_id}")
                continue
            verified_payload = {
                "id": str(verified_payload.get("id") or ""),
                "status": "completed",
                "action_type": str(verified_payload.get("action_type") or ""),
                "artifact_paths": verified_artifact_paths,
                "evidence_ids": _string_list(verified_payload.get("evidence_ids")),
                "verified": True,
            }
        elif artifact_type == "golden_experiment_result":
            experiment_row = _row_dict(
                conn.execute(
                    """
                    SELECT er.status AS run_status, re.status AS evaluation_status,
                           re.metric_json, re.raw_json AS evaluation_raw_json,
                           ed.decision_type, er.plan_json, er.raw_json,
                           er.run_id, er.topic_id
                    FROM experiment_runs er
                    JOIN result_evaluations re ON re.experiment_run_id=er.id
                    JOIN experiment_decisions ed ON ed.experiment_run_id=er.id
                    WHERE er.id=? AND er.topic_id=? AND ed.topic_id=?
                    """,
                    (
                        str(verified_payload.get("id") or ""),
                        dossier_topic_id,
                        dossier_topic_id,
                    ),
                ).fetchone()
            )
            metrics = _loads(experiment_row.get("metric_json"))
            experiment_plan = _loads(experiment_row.get("plan_json"))
            experiment_raw = _loads(experiment_row.get("raw_json"))
            evaluation_raw = _loads(experiment_row.get("evaluation_raw_json"))
            expected_evidence = set(
                _string_list(experiment_plan.get("evidence_ids"))
                + _string_list(experiment_raw.get("evidence_ids"))
            )
            received_evidence = set(_string_list(verified_payload.get("evidence_ids")))
            baseline = _mapping(verified_payload.get("baseline"))
            metric = _mapping(verified_payload.get("metric"))
            persisted_run_id = str(experiment_row.get("run_id") or "")
            evaluation_source = str(evaluation_raw.get("source") or "")
            verified_external = (
                evaluation_source == "verified_external_hotpotqa_import"
            )
            if verified_external and not is_verified_external_hotpotqa_import(
                conn, str(verified_payload.get("id") or "")
            ):
                blockers.append(f"component_artifact_unverified:{artifact_id}")
                continue
            lifecycle = _mapping(experiment_raw.get("strict_lifecycle"))
            associated_run_ids = {
                persisted_run_id,
                *_string_list(lifecycle.get("contract_run_ids")),
            }
            strict_lifecycle = (
                evaluation_source == "strict_experiment_lifecycle"
            )
            expected_measurement_run_id = (
                persisted_run_id if strict_lifecycle else golden_run_id
            )
            if (
                not experiment_row
                or str(experiment_row.get("run_status") or "") not in {"executed_passed", "executed_failed"}
                or str(experiment_row.get("evaluation_status") or "") not in {"passed", "failed"}
                or str(verified_payload.get("status") or "") != "measured"
                or str(verified_payload.get("measurement_class") or "") != "research_outcome"
                or str(metrics.get("measurement_class") or "") != "research_outcome"
                or str(evaluation_raw.get("measurement_class") or "") != "research_outcome"
                or str(verified_payload.get("run_id") or "") != golden_run_id
                or str(verified_payload.get("topic_id") or "") != dossier_topic_id
                or (
                    golden_run_id not in associated_run_ids
                    if strict_lifecycle
                    else persisted_run_id != golden_run_id
                )
                or str(experiment_row.get("topic_id") or "") != dossier_topic_id
                or str(metrics.get("run_id") or "")
                != expected_measurement_run_id
                or str(metrics.get("topic_id") or "") != dossier_topic_id
                or str(evaluation_raw.get("run_id") or "")
                != expected_measurement_run_id
                or str(evaluation_raw.get("topic_id") or "") != dossier_topic_id
                or evaluation_source not in {
                    "guarded_experiment_executor",
                    "strict_experiment_lifecycle",
                    "verified_external_hotpotqa_import",
                }
                or str(baseline.get("name") or "") != str(metrics.get("metric_name") or "")
                or baseline.get("value") != metrics.get("baseline_score")
                or str(metric.get("name") or "") != str(metrics.get("metric_name") or "")
                or metric.get("value") != metrics.get("candidate_score")
                or str(verified_payload.get("decision") or "")
                != _decision_name(experiment_row.get("decision_type"))
                or not received_evidence
                or received_evidence != expected_evidence
                or set(_string_list(metrics.get("evidence_ids"))) != expected_evidence
                or set(_string_list(evaluation_raw.get("evidence_ids"))) != expected_evidence
                or not received_evidence.issubset(allowed_evidence_ids)
            ):
                blockers.append(f"component_artifact_unverified:{artifact_id}")
                continue
            verified_payload = {**verified_payload, "verified": True}
        component_payloads[artifact_type].append(verified_payload)

    manifest["investigation_rounds"] = component_payloads["golden_investigation_round"]
    if component_payloads["golden_operator_analysis"]:
        manifest["operator_analysis"] = component_payloads["golden_operator_analysis"][-1]
    manifest["model_runs"] = component_payloads["golden_model_receipt"]
    if component_payloads["golden_paper_atlas"]:
        manifest["paper_atlas"] = component_payloads["golden_paper_atlas"][-1]
    manifest["reviews"] = {
        "formal": component_payloads["golden_formal_review"],
        "visual": component_payloads["golden_visual_review"],
    }
    if component_payloads["golden_privacy_review"]:
        deterministic_findings = sorted(
            {
                finding
                for output in component_payloads["golden_output_view"]
                for finding in _string_list(output.get("privacy_findings"))
            }
        )
        declared = component_payloads["golden_privacy_review"][-1]
        manifest["privacy_review"] = {
            "public_private_leak_count": sum(
                1 for finding in deterministic_findings if finding.startswith("private_evidence_exposed:")
            ),
            "critical_blockers": sorted(
                set(_string_list(declared.get("critical_blockers")) + deterministic_findings)
            ),
            "verified": not deterministic_findings,
        }
    output_views = {
        str(payload.get("view") or ""): payload
        for payload in component_payloads["golden_output_view"]
        if str(payload.get("view") or "").strip()
    }
    manifest["outputs"] = {
        "views": output_views,
        "semantic_hashes": {
            view: str(payload.get("semantic_hash") or "")
            for view, payload in output_views.items()
        },
    }
    manifest["research_actions"] = component_payloads["golden_research_action"]
    manifest["experiments"] = component_payloads["golden_experiment_result"]
    return blockers


def _live_reference_integrity_blockers(conn: Any, manifest: dict[str, Any]) -> list[str]:
    allowed_evidence_ids = {
        str(item.get("id") or "") for item in _items(manifest.get("evidence")) if str(item.get("id") or "")
    }
    blockers: set[str] = set()

    def check_evidence(context: str, values: Any) -> None:
        for evidence_id in _string_list(values):
            if evidence_id not in allowed_evidence_ids:
                blockers.add(f"unresolved_evidence_reference:{context}:{evidence_id}")

    for item in _items(manifest.get("investigation_rounds")):
        check_evidence("investigation_round", item.get("new_evidence_ids"))
    for item in _items(manifest.get("hypotheses")):
        check_evidence("hypothesis", item.get("evidence_ids"))
    for item in _items(manifest.get("forecasts")):
        check_evidence("forecast", item.get("evidence_ids"))
    for item in _items(manifest.get("research_actions")):
        check_evidence("research_action", item.get("evidence_ids"))
    for item in _items(manifest.get("experiments")):
        check_evidence("experiment", item.get("evidence_ids"))
    branch_chunk_ids: set[str] = set()
    for item in _items(manifest.get("branch_coverage")):
        check_evidence("research_branch", item.get("evidence_ids"))
        branch_chunk_ids.update(_string_list(item.get("chunk_ids")))

    operator = _mapping(manifest.get("operator_analysis"))
    check_evidence("operator_analysis", _mapping(operator.get("neutral_baseline")).get("evidence_ids"))
    expert_chunk_ids: set[str] = set()
    for item in _items(operator.get("contributions")):
        check_evidence("operator_analysis", item.get("evidence_ids"))
        expert_chunk_ids.update(_string_list(item.get("expert_corpus_chunk_ids")))
    check_evidence("operator_analysis", _mapping(operator.get("debate")).get("evidence_ids"))

    for item in _mapping(manifest.get("outputs")).get("views", {}).values():
        if isinstance(item, dict):
            check_evidence("output_projection", item.get("semantic_source_ids"))

    if expert_chunk_ids:
        placeholders = ",".join("?" for _ in expert_chunk_ids)
        resolved = {
            str(_row_dict(row).get("chunk_ref") or "")
            for row in conn.execute(
                f"""
                SELECT text_chunk_ref AS chunk_ref FROM expert_corpus_documents
                WHERE text_chunk_ref IN ({placeholders})
                UNION
                SELECT id AS chunk_ref FROM document_chunks WHERE id IN ({placeholders})
                """,
                (*tuple(sorted(expert_chunk_ids)), *tuple(sorted(expert_chunk_ids))),
            ).fetchall()
        }
        for chunk_id in expert_chunk_ids - resolved:
            blockers.add(f"unresolved_expert_corpus_chunk:{chunk_id}")
    if branch_chunk_ids:
        placeholders = ",".join("?" for _ in branch_chunk_ids)
        resolved = {
            str(_row_dict(row).get("chunk_ref") or "")
            for row in conn.execute(
                f"SELECT id AS chunk_ref FROM document_chunks WHERE id IN ({placeholders})",
                tuple(sorted(branch_chunk_ids)),
            ).fetchall()
        }
        for chunk_id in branch_chunk_ids - resolved:
            blockers.add(f"unresolved_research_branch_chunk:{chunk_id}")
    return sorted(blockers)


def _empty_live_manifest(*, case_id: str, dossier_id: str) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "case_id": case_id,
        "dossier_id": dossier_id,
        "mode": "live",
        "manifest_origin": "persisted_runtime",
        "dossier_snapshot": {},
        "evidence": [],
        "questions": [],
        "investigation_rounds": [],
        "hypotheses": [],
        "experiments": [],
        "research_actions": [],
        "forecasts": [],
        "branch_coverage": [],
        "paper_atlas": {
            "factual_node_count": 0,
            "evidence_resolved_node_count": 0,
            "factual_edge_count": 0,
            "evidence_resolved_edge_count": 0,
        },
        "reviews": {"formal": [], "visual": []},
        "model_runs": [],
        "outputs": {"views": {}, "semantic_hashes": {}},
    }


def build_golden_dossier_manifest(
    conn: Any,
    *,
    case_id: str,
    dossier_id: str | None = None,
    golden_run_id: str | None = None,
) -> dict[str, Any]:
    """Build a conservative live manifest from persisted dossier state.

    The extractor does not infer missing research products. A source family
    must be explicit in persisted provenance, documents require real chunks,
    and experiments require executed metrics plus a recorded decision.
    Missing products remain empty so the evaluator reports the exact hard gate.
    """

    if hasattr(conn, "row_factory"):
        try:
            import sqlite3

            conn.row_factory = sqlite3.Row
        except (AttributeError, TypeError):
            pass

    selected: dict[str, Any] = {}
    if dossier_id:
        selected = _row_dict(
            conn.execute("SELECT * FROM research_dossiers WHERE id=?", (dossier_id,)).fetchone()
        )
    else:
        rows = conn.execute("SELECT * FROM research_dossiers ORDER BY updated_at DESC").fetchall()
        for row in rows:
            candidate = _row_dict(row)
            raw = _loads(candidate.get("raw_json"))
            if str(raw.get("golden_case_id") or "") == case_id or str(candidate.get("slug") or "") == case_id:
                selected = candidate
                break

    resolved_dossier_id = str(selected.get("id") or dossier_id or "")
    manifest = _empty_live_manifest(case_id=case_id, dossier_id=resolved_dossier_id)
    manifest["golden_run_id"] = str(golden_run_id or "")
    if not selected:
        manifest["build_receipt"] = {"status": "blocked", "blockers": ["dossier_not_found"]}
        return manifest

    manifest["dossier"] = {
        "id": resolved_dossier_id,
        "slug": str(selected.get("slug") or ""),
        "title": str(selected.get("title") or ""),
        "primary_topic_id": str(selected.get("primary_topic_id") or ""),
        "version": int(selected.get("version") or 0),
    }
    selected_raw = _loads(selected.get("raw_json"))
    snapshot = _row_dict(
        conn.execute(
            """
            SELECT id, dossier_version, snapshot_json, content_sha256
            FROM dossier_snapshots
            WHERE dossier_id=?
            ORDER BY dossier_version DESC, created_at DESC
            LIMIT 1
            """,
            (resolved_dossier_id,),
        ).fetchone()
    )
    build_blockers: list[str] = []
    if str(selected_raw.get("golden_case_id") or "") != case_id:
        build_blockers.append("dossier_case_binding_missing_or_mismatch")
    snapshot_payload: dict[str, Any] = {}
    if snapshot:
        manifest["dossier_snapshot"] = {
            "id": str(snapshot.get("id") or ""),
            "version": int(snapshot.get("dossier_version") or 0),
            "content_sha256": str(snapshot.get("content_sha256") or ""),
        }
        if int(snapshot.get("dossier_version") or 0) != int(selected.get("version") or 0):
            build_blockers.append("current_dossier_snapshot_missing")
        raw_snapshot_json = snapshot.get("snapshot_json")
        try:
            decoded_snapshot = json.loads(raw_snapshot_json) if isinstance(raw_snapshot_json, str) else raw_snapshot_json
        except (TypeError, ValueError):
            decoded_snapshot = None
        if not isinstance(decoded_snapshot, dict):
            build_blockers.append("dossier_snapshot_invalid")
        else:
            snapshot_payload = decoded_snapshot
            if _canonical_sha256(snapshot_payload) != str(snapshot.get("content_sha256") or ""):
                build_blockers.append("dossier_snapshot_hash_mismatch")
    else:
        build_blockers.append("immutable_dossier_snapshot_missing")

    evidence: list[dict[str, Any]] = []
    for frozen_evidence in _items(snapshot_payload.get("evidence")):
        document_id = str(frozen_evidence.get("source_document_id") or "")
        frozen_raw = _mapping(frozen_evidence.get("raw"))
        frozen_source = _mapping(frozen_raw.get("snapshot_source"))
        readable_chars = int(frozen_source.get("full_text_char_count") or 0)
        source_url = str(frozen_source.get("source_url") or "")
        source_family = str(frozen_source.get("source_family") or "")
        if document_id and frozen_source:
            document_chunk_id = str(frozen_source.get("document_chunk_id") or "")
            params: list[Any] = [document_id]
            chunk_filter = ""
            if document_chunk_id:
                chunk_filter = " AND id=?"
                params.append(document_chunk_id)
            current_chunks = conn.execute(
                f"""
                SELECT id, text FROM document_chunks
                WHERE document_id=?{chunk_filter}
                ORDER BY chunk_index ASC, id ASC
                """,
                tuple(params),
            ).fetchall()
            current_fingerprints = [
                {
                    "id": str(_row_dict(row).get("id") or ""),
                    "sha256": hashlib.sha256(
                        str(_row_dict(row).get("text") or "").encode("utf-8")
                    ).hexdigest(),
                }
                for row in current_chunks
            ]
            if _canonical_sha256(current_fingerprints) != str(
                frozen_source.get("content_sha256") or ""
            ):
                build_blockers.append(
                    "snapshot_evidence_content_changed:"
                    + str(frozen_evidence.get("evidence_id") or frozen_evidence.get("id") or "")
                )
        elif document_id:
            build_blockers.append(
                "snapshot_evidence_material_missing:"
                + str(frozen_evidence.get("evidence_id") or frozen_evidence.get("id") or "")
            )
        hostname = (urlparse(source_url).hostname or "").lower()
        evidence.append(
            {
                "id": str(frozen_evidence.get("evidence_id") or frozen_evidence.get("id") or ""),
                "source_family": source_family,
                "source_host": hostname,
                "full_text_status": "readable" if readable_chars >= 500 else "metadata",
                "full_text_char_count": readable_chars,
                "document_id": document_id,
                "chunk_ids": [document_chunk_id] if document_chunk_id else [],
                "source_url": source_url,
                "privacy_scope": str(frozen_evidence.get("privacy_scope") or ""),
            }
        )
    manifest["evidence"] = evidence
    manifest["branch_coverage"] = [
        {
            "branch_id": str(row.get("branch_id") or ""),
            "status": str(row.get("status") or ""),
            "document_ids": _string_list(row.get("document_ids")),
            "chunk_ids": _string_list(row.get("chunk_ids")),
            "evidence_ids": _string_list(row.get("evidence_ids")),
        }
        for row in _items(snapshot_payload.get("branch_coverage"))
    ]

    manifest["questions"] = [
        {
            "id": str(row.get("id") or ""),
            "parent_question_id": str(row.get("parent_question_id") or ""),
            "depth": int(row.get("depth") or 0),
            "question": str(row.get("question_text") or ""),
            "status": str(row.get("status") or ""),
        }
        for row in _items(snapshot_payload.get("questions"))
    ]
    manifest["hypotheses"] = [
        {
            "id": str(row.get("id") or ""),
            "statement": str(row.get("statement") or ""),
            "falsification_criteria": str(row.get("falsification_criteria") or ""),
            "status": str(row.get("status") or ""),
            "evidence_ids": _string_list(row.get("evidence_ids")),
        }
        for row in _items(snapshot_payload.get("hypotheses"))
    ]
    manifest["forecasts"] = [
        {
            "id": str(row.get("id") or ""),
            "forecast": str(row.get("forecast_text") or ""),
            "horizon": str(row.get("horizon") or ""),
            "triggers": _string_list(row.get("trigger_conditions")),
            "disconfirming_conditions": _string_list(row.get("disconfirming_conditions")),
            "evidence_ids": _string_list(row.get("evidence_ids")),
        }
        for row in _items(snapshot_payload.get("forecasts"))
    ]

    topic_id = str(selected.get("primary_topic_id") or "")
    if topic_id:
        measured_experiment_count = 0
        if golden_run_id:
            metric_rows = conn.execute(
                """
                SELECT re.metric_json
                FROM experiment_runs er
                JOIN result_evaluations re ON re.experiment_run_id=er.id
                JOIN experiment_decisions ed ON ed.experiment_run_id=er.id
                WHERE er.run_id=? AND er.topic_id=? AND ed.topic_id=?
                """,
                (golden_run_id, topic_id, topic_id),
            ).fetchall()
            measured_experiment_count = sum(
                1
                for row in metric_rows
                if str(_loads(_row_dict(row).get("metric_json")).get("measurement_class") or "")
                == "research_outcome"
            )
        completed_action_count = conn.execute(
            """
            SELECT COUNT(*) FROM research_action_items
            WHERE topic_id=? AND status='completed_validated'
            """,
            (topic_id,),
        ).fetchone()[0]
        manifest["runtime_diagnostics"] = {
            "topic_id": topic_id,
            "measured_experiment_count": int(measured_experiment_count or 0),
            "completed_action_count": int(completed_action_count or 0),
            "acceptance_source": "same_run_verified_receipts_only",
        }

    build_blockers.extend(
        _merge_verified_component_receipts(
            conn,
            manifest,
            dossier_id=resolved_dossier_id,
            case_id=case_id,
            snapshot_sha256=str(snapshot.get("content_sha256") or ""),
            golden_run_id=golden_run_id,
            private_evidence_ids={
                str(item.get("id") or "")
                for item in evidence
                if str(item.get("privacy_scope") or "") not in {"", "public"}
            },
        )
    )
    build_blockers.extend(_live_reference_integrity_blockers(conn, manifest))
    build_blockers = list(dict.fromkeys(build_blockers))

    manifest["build_receipt"] = {
        "status": "blocked" if build_blockers else "pass",
        "blockers": build_blockers,
    }
    return manifest


def evaluate_persisted_golden_dossier(
    conn: Any,
    *,
    case_id: str,
    dossier_id: str,
    golden_run_id: str,
    case: GoldenDossierCase,
) -> tuple[dict[str, Any], GoldenDossierEvaluation]:
    """Build and evaluate a live dossier without accepting caller-supplied manifests."""

    manifest = build_golden_dossier_manifest(
        conn,
        case_id=case_id,
        dossier_id=dossier_id,
        golden_run_id=golden_run_id,
    )
    return manifest, _evaluate_golden_dossier_manifest(manifest, case=case, allow_live=True)


def load_golden_dossier_cases(path: Path) -> dict[str, GoldenDossierCase]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    defaults = _mapping(payload.get("defaults"))
    cases: dict[str, GoldenDossierCase] = {}
    for raw_case in _items(payload.get("cases")):
        merged = {**defaults, **raw_case}
        case = GoldenDossierCase(
            id=str(merged["id"]),
            title=str(merged["title"]),
            paper_centered=bool(merged.get("paper_centered", False)),
            minimum_independent_source_families=int(merged["minimum_independent_source_families"]),
            minimum_full_documents=int(merged["minimum_full_documents"]),
            minimum_question_tree_depth=int(merged["minimum_question_tree_depth"]),
            minimum_positive_evidence_gain_rounds=int(merged["minimum_positive_evidence_gain_rounds"]),
            minimum_falsifiable_hypotheses=int(merged["minimum_falsifiable_hypotheses"]),
            minimum_grounded_operator_contributions=int(merged["minimum_grounded_operator_contributions"]),
            minimum_materialized_research_actions=int(merged["minimum_materialized_research_actions"]),
            minimum_measured_experiments=int(merged["minimum_measured_experiments"]),
            minimum_forecasts_with_falsifier=int(merged["minimum_forecasts_with_falsifier"]),
            minimum_paper_atlas_evidence_coverage=float(merged["minimum_paper_atlas_evidence_coverage"]),
            minimum_paper_atlas_resolved_nodes=int(merged["minimum_paper_atlas_resolved_nodes"]),
            minimum_paper_atlas_resolved_edges=int(merged["minimum_paper_atlas_resolved_edges"]),
            minimum_formal_review_rounds=int(merged["minimum_formal_review_rounds"]),
            required_research_branches=tuple(
                str(item) for item in merged.get("required_research_branches", [])
            ),
            minimum_branch_documents=int(merged.get("minimum_branch_documents", 0)),
            minimum_branch_chunks=int(merged.get("minimum_branch_chunks", 0)),
            required_model_stages=tuple(str(item) for item in merged["required_model_stages"]),
            requires_neutral_baseline=bool(merged["requires_neutral_baseline"]),
            required_output_views=tuple(str(item) for item in merged["required_output_views"]),
        )
        cases[case.id] = case
    return cases


def _output_parity_status(
    manifest: dict[str, Any],
    required_views: tuple[str, ...],
    *,
    require_verified_artifacts: bool = False,
) -> tuple[str, bool]:
    outputs = _mapping(manifest.get("outputs"))
    if not require_verified_artifacts:
        hashes = _mapping(outputs.get("semantic_hashes"))
        values = [str(hashes.get(view) or "") for view in required_views]
        return (
            ("pass" if values and all(values) and len(set(values)) == 1 else "fail"),
            True,
        )

    views = _mapping(outputs.get("views"))
    verified_views: list[dict[str, Any]] = []
    for view in required_views:
        payload = _mapping(views.get(view))
        if not (
            payload.get("verified") is True
            and payload.get("visible_semantics_verified") is True
            and str(payload.get("artifact_path") or "").strip()
            and str(payload.get("content_sha256") or "").strip()
            and str(payload.get("semantic_hash") or "").strip()
        ):
            return "fail", False
        verified_views.append(payload)
    semantic_hashes = [str(payload["semantic_hash"]) for payload in verified_views]
    expected_semantic_hash = _semantic_projection_sha256(
        semantic_projection(manifest)
    )
    return (
        (
            "pass"
            if semantic_hashes
            and len(set(semantic_hashes)) == 1
            and semantic_hashes[0] == expected_semantic_hash
            else "fail"
        ),
        True,
    )


def _research_branch_coverage(
    manifest: dict[str, Any],
    *,
    case: GoldenDossierCase,
    evidence: list[dict[str, Any]],
    full_document_ids: set[str],
) -> tuple[int, str, list[str]]:
    required = case.required_research_branches
    if not required:
        return 0, "not_required", []

    records_by_branch: dict[str, list[dict[str, Any]]] = {}
    for item in _items(manifest.get("branch_coverage")):
        branch_id = str(item.get("branch_id") or "").strip()
        if branch_id:
            records_by_branch.setdefault(branch_id, []).append(item)

    evidence_by_id = {
        str(item.get("id") or ""): item
        for item in evidence
        if str(item.get("id") or "")
    }
    blockers: list[str] = []
    covered_count = 0
    for branch_id in required:
        records = records_by_branch.get(branch_id, [])
        if not records:
            blockers.append(f"research_branch_missing:{branch_id}")
            continue
        if len(records) != 1:
            blockers.append(f"research_branch_duplicate:{branch_id}")
            continue
        record = records[0]
        branch_blockers: list[str] = []
        if str(record.get("status") or "").lower() not in {
            "covered",
            "pass",
            "passed",
            "completed",
        }:
            branch_blockers.append(f"research_branch_not_covered:{branch_id}")

        evidence_ids = set(_string_list(record.get("evidence_ids")))
        unresolved_evidence = evidence_ids - set(evidence_by_id)
        if not evidence_ids:
            branch_blockers.append(f"research_branch_evidence_missing:{branch_id}")
        elif unresolved_evidence:
            branch_blockers.append(f"research_branch_unresolved_evidence:{branch_id}")

        selected_evidence = [
            evidence_by_id[evidence_id]
            for evidence_id in evidence_ids
            if evidence_id in evidence_by_id
        ]
        allowed_documents = {
            str(item.get("document_id") or "")
            for item in selected_evidence
            if str(item.get("document_id") or "") in full_document_ids
        }
        allowed_chunks = {
            chunk_id
            for item in selected_evidence
            for chunk_id in _string_list(item.get("chunk_ids"))
        }
        document_ids = set(_string_list(record.get("document_ids")))
        chunk_ids = set(_string_list(record.get("chunk_ids")))
        if len(document_ids) < case.minimum_branch_documents:
            branch_blockers.append(
                f"research_branch_documents_below_{case.minimum_branch_documents}:{branch_id}"
            )
        if not document_ids.issubset(allowed_documents):
            branch_blockers.append(f"research_branch_unresolved_documents:{branch_id}")
        if len(chunk_ids) < case.minimum_branch_chunks:
            branch_blockers.append(
                f"research_branch_chunks_below_{case.minimum_branch_chunks}:{branch_id}"
            )
        if not chunk_ids.issubset(allowed_chunks):
            branch_blockers.append(f"research_branch_unresolved_chunks:{branch_id}")

        if branch_blockers:
            blockers.extend(branch_blockers)
        else:
            covered_count += 1

    extra_branches = sorted(set(records_by_branch) - set(required))
    for branch_id in extra_branches:
        blockers.append(f"research_branch_not_in_case:{branch_id}")
    return covered_count, ("pass" if not blockers else "fail"), blockers


def _evaluate_golden_dossier_manifest(
    manifest: dict[str, Any],
    *,
    case: GoldenDossierCase,
    allow_live: bool,
) -> GoldenDossierEvaluation:
    evaluator_version = "golden-dossier-evaluator-v6"
    manifest_sha256 = hashlib.sha256(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    evaluation_id = "golden_eval_" + hashlib.sha256(
        f"{evaluator_version}:{case.id}:{manifest_sha256}".encode("utf-8")
    ).hexdigest()[:24]
    mode = str(manifest.get("mode") or "")
    manifest_origin = str(manifest.get("manifest_origin") or "")
    trusted_live_run = (
        mode == "live"
        and manifest_origin in {"live_run", "persisted_runtime"}
        and allow_live
    )
    snapshot = _mapping(manifest.get("dossier_snapshot"))
    evidence = _items(manifest.get("evidence"))
    source_families = {
        str(item.get("source_family") or "")
        for item in evidence
        if str(item.get("source_family") or "")
    }
    full_document_ids = {
        str(item.get("document_id") or item.get("id") or "")
        for item in evidence
        if str(item.get("full_text_status") or "") in {"full", "readable", "complete"}
    }
    (
        covered_research_branch_count,
        research_branch_coverage_status,
        research_branch_blockers,
    ) = _research_branch_coverage(
        manifest,
        case=case,
        evidence=evidence,
        full_document_ids=full_document_ids,
    )
    questions = _items(manifest.get("questions"))
    question_depth = max((int(item.get("depth") or 0) for item in questions), default=0)
    positive_evidence_gain_rounds = [
        item
        for item in _items(manifest.get("investigation_rounds"))
        if str(item.get("status") or "") in {"pass", "passed", "completed"}
        and float(item.get("evidence_gain") or 0) > 0
        and bool(item.get("new_evidence_ids"))
    ]
    falsifiable_hypotheses = [
        item
        for item in _items(manifest.get("hypotheses"))
        if str(item.get("statement") or "").strip()
        and str(item.get("falsification_criteria") or "").strip()
    ]
    measured_experiments = []
    expected_run_id = str(manifest.get("golden_run_id") or "")
    expected_topic_id = str(_mapping(manifest.get("dossier")).get("primary_topic_id") or "")
    manifest_evidence_ids = {
        str(item.get("id") or "")
        for item in evidence
        if str(item.get("id") or "")
    }
    for item in _items(manifest.get("experiments")):
        baseline = _mapping(item.get("baseline"))
        metric = _mapping(item.get("metric"))
        if (
            str(item.get("status") or "") == "measured"
            and str(item.get("measurement_class") or "") == "research_outcome"
            and expected_run_id
            and expected_topic_id
            and str(item.get("run_id") or "") == expected_run_id
            and str(item.get("topic_id") or "") == expected_topic_id
            and bool(_string_list(item.get("evidence_ids")))
            and set(_string_list(item.get("evidence_ids"))).issubset(manifest_evidence_ids)
            and str(baseline.get("name") or "")
            and baseline.get("value") is not None
            and str(metric.get("name") or "")
            and metric.get("value") is not None
            and str(item.get("decision") or "") in {"keep", "revert", "proposal", "inconclusive"}
        ):
            measured_experiments.append(item)
    forecasts = [
        item
        for item in _items(manifest.get("forecasts"))
        if _items(item.get("triggers"))
        or (
            isinstance(item.get("triggers"), list)
            and any(str(value).strip() for value in item["triggers"])
        )
    ]
    operator_analysis = _mapping(manifest.get("operator_analysis"))
    grounded_operator_contributions = [
        item
        for item in _items(operator_analysis.get("contributions"))
        if str(item.get("status") or "") in {"pass", "passed", "completed"}
        and bool(item.get("expert_corpus_chunk_ids"))
        and bool(item.get("evidence_ids"))
    ]
    neutral_baseline = _mapping(operator_analysis.get("neutral_baseline"))
    neutral_baseline_present = (
        str(neutral_baseline.get("status") or "") in {"pass", "passed", "completed"}
        and bool(neutral_baseline.get("evidence_ids"))
    )
    materialized_research_actions = [
        item
        for item in _items(manifest.get("research_actions"))
        if str(item.get("status") or "") == "completed"
        and bool(item.get("artifact_paths"))
        and bool(item.get("evidence_ids"))
    ]
    forecasts = [
        item
        for item in forecasts
        if isinstance(item.get("disconfirming_conditions"), list)
        and any(str(value).strip() for value in item["disconfirming_conditions"])
        and bool(str(item.get("horizon") or "").strip())
        and isinstance(item.get("evidence_ids"), list)
        and any(str(value).strip() for value in item["evidence_ids"])
    ]
    atlas = _mapping(manifest.get("paper_atlas"))
    atlas_nodes = int(atlas.get("factual_node_count") or 0)
    resolved_nodes = int(atlas.get("evidence_resolved_node_count") or 0)
    resolved_edges = int(atlas.get("evidence_resolved_edge_count") or 0)
    atlas_coverage = min(1.0, resolved_nodes / atlas_nodes) if atlas_nodes else (1.0 if not case.paper_centered else 0.0)
    reviews = _mapping(manifest.get("reviews"))
    completed_formal_reviews = sorted(
        (
            item
            for item in _items(reviews.get("formal"))
            if str(item.get("status") or "").lower()
            in {"pass", "passed", "completed", "revise"}
        ),
        key=lambda item: int(item.get("round") or 0),
    )
    formal_rounds = len(completed_formal_reviews)
    formal_review_final_pass = bool(
        completed_formal_reviews
        and str(completed_formal_reviews[-1].get("status") or "").lower()
        in {"pass", "passed", "completed"}
    )
    successful_visual_reviews = [
        item
        for item in _items(reviews.get("visual"))
        if str(item.get("status") or "").lower() in {"pass", "passed", "completed"}
        and not (item.get("critical_blockers") or [])
    ]
    critical_visual_blockers = sum(
        len(item.get("critical_blockers") or [])
        for item in _items(reviews.get("visual"))
        if isinstance(item.get("critical_blockers") or [], list)
    )
    privacy_review = _mapping(manifest.get("privacy_review"))
    critical_privacy_blockers = len(privacy_review.get("critical_blockers") or []) if isinstance(
        privacy_review.get("critical_blockers") or [], list
    ) else 1
    fallback_statuses = {
        "fallback",
        "synthetic",
        "unavailable",
        "skipped_missing_credentials",
        "blocked_model_unavailable",
    }
    model_runs = _items(manifest.get("model_runs"))
    synthetic_fallback_count = sum(
        1
        for item in model_runs
        if str(item.get("status") or "") in fallback_statuses
    )
    missing_model_stages: list[str] = []
    for stage in case.required_model_stages:
        valid = any(
            str(item.get("stage") or "") == stage
            and str(item.get("status") or "") in {"pass", "passed", "completed"}
            and bool(str(item.get("provider") or "").strip())
            and bool(str(item.get("receipt_id") or "").strip())
            for item in model_runs
        )
        if not valid:
            missing_model_stages.append(stage)
    required_model_stage_status = "pass" if not missing_model_stages else "fail"
    parity, live_output_artifacts_verified = _output_parity_status(
        manifest,
        case.required_output_views,
        require_verified_artifacts=trusted_live_run,
    )
    live_privacy_review_verified = (
        privacy_review.get("verified") is True
        and int(privacy_review.get("public_private_leak_count") or 0) == 0
        and critical_privacy_blockers == 0
    )

    blockers: list[str] = []
    build_receipt = _mapping(manifest.get("build_receipt"))
    for blocker in build_receipt.get("blockers") or []:
        value = str(blocker or "").strip()
        if value:
            blockers.append(f"manifest_build:{value}")
    if len(source_families) < case.minimum_independent_source_families:
        blockers.append(f"independent_source_families_below_{case.minimum_independent_source_families}")
    if len(full_document_ids) < case.minimum_full_documents:
        blockers.append(f"full_document_count_below_{case.minimum_full_documents}")
    blockers.extend(research_branch_blockers)
    if question_depth < case.minimum_question_tree_depth:
        blockers.append(f"question_tree_depth_below_{case.minimum_question_tree_depth}")
    if len(positive_evidence_gain_rounds) < case.minimum_positive_evidence_gain_rounds:
        blockers.append(f"positive_evidence_gain_rounds_below_{case.minimum_positive_evidence_gain_rounds}")
    if len(falsifiable_hypotheses) < case.minimum_falsifiable_hypotheses:
        blockers.append(f"falsifiable_hypotheses_below_{case.minimum_falsifiable_hypotheses}")
    if len(grounded_operator_contributions) < case.minimum_grounded_operator_contributions:
        blockers.append(f"grounded_operator_contributions_below_{case.minimum_grounded_operator_contributions}")
    if case.requires_neutral_baseline and not neutral_baseline_present:
        blockers.append("neutral_baseline_missing_or_ungrounded")
    for stage in missing_model_stages:
        blockers.append(f"required_model_stage_missing_or_unverified:{stage}")
    if len(materialized_research_actions) < case.minimum_materialized_research_actions:
        blockers.append(f"materialized_research_actions_below_{case.minimum_materialized_research_actions}")
    if len(measured_experiments) < case.minimum_measured_experiments:
        blockers.append(f"measured_experiments_below_{case.minimum_measured_experiments}")
    if len(forecasts) < case.minimum_forecasts_with_falsifier:
        blockers.append(f"forecasts_with_falsifier_below_{case.minimum_forecasts_with_falsifier}")
    if atlas_coverage < case.minimum_paper_atlas_evidence_coverage:
        blockers.append("paper_atlas_evidence_coverage_below_threshold")
    if resolved_nodes < case.minimum_paper_atlas_resolved_nodes:
        blockers.append(
            f"paper_atlas_resolved_nodes_below_{case.minimum_paper_atlas_resolved_nodes}"
        )
    if resolved_edges < case.minimum_paper_atlas_resolved_edges:
        blockers.append(
            f"paper_atlas_resolved_edges_below_{case.minimum_paper_atlas_resolved_edges}"
        )
    if formal_rounds < case.minimum_formal_review_rounds:
        blockers.append(f"formal_review_rounds_below_{case.minimum_formal_review_rounds}")
    if not formal_review_final_pass:
        blockers.append("formal_review_final_pass_missing")
    if not successful_visual_reviews:
        blockers.append("successful_visual_review_missing")
    if critical_visual_blockers:
        blockers.append("critical_visual_blockers_present")
    if critical_privacy_blockers:
        blockers.append("critical_privacy_blockers_present")
    if synthetic_fallback_count:
        blockers.append("synthetic_or_model_fallback_present")
    if parity != "pass":
        blockers.append("output_semantic_parity_failed")
    if trusted_live_run and not live_output_artifacts_verified:
        blockers.append("live_output_artifacts_unverified")
    if trusted_live_run and not live_privacy_review_verified:
        blockers.append("live_privacy_review_unverified")

    live_readiness_blockers: list[str] = []
    if mode != "live":
        live_readiness_blockers.append("live_mode_required")
    if manifest_origin not in {"live_run", "persisted_runtime"}:
        live_readiness_blockers.append("live_manifest_origin_required")
    if mode == "live" and manifest_origin in {"live_run", "persisted_runtime"} and not allow_live:
        live_readiness_blockers.append("persisted_runtime_evaluator_required")

    conformance_status = "pass" if not blockers else "blocked"
    live_acceptance = conformance_status == "pass" and not live_readiness_blockers
    if live_acceptance:
        status = "pass"
    elif conformance_status == "pass" and mode == "fixture" and manifest_origin == "fixture":
        status = "fixture_pass"
    else:
        status = "blocked"
    return GoldenDossierEvaluation(
        evaluator_version=evaluator_version,
        evaluation_id=evaluation_id,
        manifest_sha256=manifest_sha256,
        manifest_mode=mode,
        manifest_origin=manifest_origin,
        dossier_snapshot_id=str(snapshot.get("id") or ""),
        case_id=case.id,
        dossier_id=str(manifest.get("dossier_id") or ""),
        status=status,
        conformance_status=conformance_status,
        live_acceptance=live_acceptance,
        independent_source_families=len(source_families),
        full_document_count=len(full_document_ids),
        question_tree_depth=question_depth,
        positive_evidence_gain_round_count=len(positive_evidence_gain_rounds),
        falsifiable_hypothesis_count=len(falsifiable_hypotheses),
        grounded_operator_contribution_count=len(grounded_operator_contributions),
        neutral_baseline_present=neutral_baseline_present,
        required_model_stage_status=required_model_stage_status,
        materialized_research_action_count=len(materialized_research_actions),
        measured_experiment_count=len(measured_experiments),
        forecast_with_falsifier_count=len(forecasts),
        paper_atlas_evidence_coverage=round(atlas_coverage, 6),
        paper_atlas_resolved_node_count=resolved_nodes,
        paper_atlas_resolved_edge_count=resolved_edges,
        formal_artifact_review_rounds=formal_rounds,
        required_research_branch_count=len(case.required_research_branches),
        covered_research_branch_count=covered_research_branch_count,
        research_branch_coverage_status=research_branch_coverage_status,
        critical_visual_blocker_count=critical_visual_blockers,
        critical_privacy_blocker_count=critical_privacy_blockers,
        synthetic_fallback_count=synthetic_fallback_count,
        output_parity_status=parity,
        blockers=tuple(blockers),
        live_readiness_blockers=tuple(live_readiness_blockers),
    )


def evaluate_golden_dossier_manifest(
    manifest: dict[str, Any],
    *,
    case: GoldenDossierCase,
) -> GoldenDossierEvaluation:
    """Evaluate fixture conformance; live acceptance requires the persisted entrypoint."""

    return _evaluate_golden_dossier_manifest(manifest, case=case, allow_live=False)
