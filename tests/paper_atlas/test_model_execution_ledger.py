from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from getinfo.harness.contracts import (
    ChildResultBinding,
    ExecutionPermit,
    GatewayReplayRecord,
    WorkerExecution,
    WorkerOutput,
    WorkerResult,
)
from getinfo.paper_atlas.contracts import digest


def execution_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.model_execution")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 model attempt ledger is missing: {exc}")


def test_failed_and_malformed_attempts_are_hashable_replay_records() -> None:
    module = execution_module()
    request = module.RequestReplayManifest.create(
        attempt_id="attempt-3",
        operation_key="ancestry_analysis",
        attempt_no=1,
        pinned_route_sha256="a" * 64,
        operation_contract_version="2",
        operation_schema_sha256="b" * 64,
        instruction_sha256="c" * 64,
        context_receipt_sha256="d" * 64,
        analysis_binding_sha256s=(),
        permit_sha256="e" * 64,
        gateway_request_hmac_sha256="f" * 64,
    )
    failed = module.ResponseReplayManifest.create(
        attempt_id="attempt-3",
        gateway_replay_record_sha256="1" * 64,
        retained_response_sha256="2" * 64,
        worker_execution_sha256="3" * 64,
        model_call_receipt_sha256="4" * 64,
        failure_kind="provider_failure",
        parse_status="provider_blocked",
        parsed_output_sha256=None,
        charged_cost_usd=Decimal("0.01"),
    )
    record = module.ModelAttemptRecord.create(
        request=request,
        response=failed,
        decision="retryable_blocked",
    )
    assert record.response.charged_cost_usd == Decimal("0.01")
    assert record.record_sha256


def test_response_manifest_binds_context_route_cost_and_failure() -> None:
    module = execution_module()
    base = dict(
        attempt_id="attempt-1",
        gateway_replay_record_sha256="1" * 64,
        retained_response_sha256="2" * 64,
        worker_execution_sha256="3" * 64,
        model_call_receipt_sha256="4" * 64,
        failure_kind=None,
        parse_status="accepted",
        parsed_output_sha256="5" * 64,
        charged_cost_usd=Decimal("0.01"),
    )
    first = module.ResponseReplayManifest.create(**base)
    second = module.ResponseReplayManifest.create(
        **(base | {"charged_cost_usd": Decimal("0.02")})
    )
    assert first.manifest_sha256 != second.manifest_sha256


def test_gateway_replay_payload_serializes_frozen_worker_mappings() -> None:
    module = execution_module()
    output = WorkerOutput(
        task_id="task-1",
        dossier_id="dossier-paper",
        context_id="context-1",
        context_receipt_sha256="a" * 64,
        status="completed",
        results=(
            WorkerResult(
                result_id="result-1",
                result_type="paper_atlas_operation",
                payload={"nested": {"accepted": True}},
                evidence_ids=("ev-a",),
            ),
        ),
        evidence_ids=("ev-a",),
    )
    execution = WorkerExecution(
        permit_id="permit-1",
        context_receipt_sha256="a" * 64,
        output=output,
        model_receipt=None,
    )
    replay = GatewayReplayRecord(
        permit_id="permit-1",
        call_id="call-1",
        request_hmac_sha256="b" * 64,
        retained_response_sha256="c" * 64,
        external_call_tail_hmac_sha256="d" * 64,
        execution_sha256="e" * 64,
        execution=execution,
        started_at_utc=datetime(2026, 7, 27, tzinfo=timezone.utc),
        completed_at_utc=datetime(2026, 7, 27, tzinfo=timezone.utc),
    )

    payload = module.gateway_replay_payload(replay)

    assert payload["execution"]["output"]["results"][0]["payload"] == {
        "nested": {"accepted": True}
    }


def test_permit_digest_serializes_frozen_child_result_mappings() -> None:
    result = WorkerResult(
        result_id="result-1",
        result_type="paper_atlas_analysis_state",
        payload={"nested": {"accepted": True}},
        evidence_ids=("ev-a",),
    )
    permit = ExecutionPermit(
        permit_id="permit-1",
        dossier_id="dossier-paper",
        task_id="task-1",
        task_type="paper_atlas_operation",
        context_id="context-1",
        context_receipt_sha256="a" * 64,
        evidence_ids=("ev-a",),
        allowed_tools=(),
        max_cost_usd=0.1,
        deadline_monotonic=200.0,
        child_result_bindings=(
            ChildResultBinding.from_result("child-1", result),
        ),
    )

    assert len(digest(permit)) == 64
