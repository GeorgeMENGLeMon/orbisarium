from __future__ import annotations

import hashlib
import hmac
import json
from typing import Mapping

from getinfo.foresight.orchestration_context import digest


def canonical_operation_result_seal_payload(
    *,
    operation_key: str,
    dossier_id: str,
    request_sha256: str,
    source_snapshot_id: str,
    source_snapshot_sha256: str,
    candidate_sha256: str,
    forecast_id: str,
    action_id: str,
    completion_event_id: str,
    successor_snapshot_id: str,
    result_sha256: str,
    completed_at: str,
) -> dict[str, object]:
    return {
        "schema": "foresight.operation_result_seal.v1",
        "operation_key": operation_key,
        "dossier_id": dossier_id,
        "request_sha256": request_sha256,
        "source_snapshot_id": source_snapshot_id,
        "source_snapshot_sha256": source_snapshot_sha256,
        "candidate_sha256": candidate_sha256,
        "status": "completed_validated",
        "forecast_id": forecast_id,
        "action_id": action_id,
        "completion_event_id": completion_event_id,
        "successor_snapshot_id": successor_snapshot_id,
        "result_sha256": result_sha256,
        "completed_at": completed_at,
    }


def seal_operation_result(
    *,
    integrity_key: bytes,
    result: Mapping[str, object],
    **bindings: str,
) -> tuple[str, str]:
    result_sha256 = digest(result)
    payload = canonical_operation_result_seal_payload(
        result_sha256=result_sha256,
        **bindings,
    )
    signature = hmac.new(
        integrity_key,
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return result_sha256, signature


__all__ = [
    "canonical_operation_result_seal_payload",
    "seal_operation_result",
]

