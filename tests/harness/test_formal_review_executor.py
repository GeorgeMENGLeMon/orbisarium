from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.formal_review_executor import (
    FormalReviewModelGateway,
    FormalRevisionExecutor,
    _sql_for,
)
from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.harness.provider_errors import ProviderTransportError
from getinfo.storage.migration_runner import apply_migrations


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 15, 8, 0, tzinfo=UTC)
KEY = b"task-12-formal-review-executor-key"
SNAPSHOT_SHA = "a" * 64
CONTEXT_SHA = "b" * 64
EVIDENCE_IDS = ("evidence_1", "evidence_2")


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


class FormalReviewDriver:
    def __init__(self, *, fail_final_review: bool = False) -> None:
        self.calls = 0
        self.fail_final_review = fail_final_review
        self.requests: list[ModelRequest] = []

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="test_provider",
            model="test-xhigh",
            reasoning_tier="xhigh",
            structured_output=True,
            context_tokens=100_000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            provider="test_provider",
            model="test-xhigh",
            status="available",
            checked_at=NOW.isoformat(),
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            provider="test_provider",
            model="test-xhigh",
            estimated_input_tokens=100,
            estimated_output_tokens=100,
            estimated_cost_usd=0.0,
            confidence="exact",
            basis="fixture",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        self.calls += 1
        round_index = (self.calls - 1) // 3 + 1
        if request.agent_id == "formal_critic":
            output = {
                "candidate_sha256": request.metadata["candidate_sha256"],
                "review_status": "needs_revision",
                "revision_requirements": [
                    f"round {round_index}: add mechanism and falsifier"
                ],
            }
        elif request.agent_id == "formal_revise":
            output = {
                "candidate_sha256": request.metadata["candidate_sha256"],
                "revised_candidate": {
                    "source_evidence_ids": list(EVIDENCE_IDS),
                    "answer": (
                        "Mechanism, evidence, falsifier, and executable experiment "
                        f"revision {round_index}."
                    ),
                    "revision_index": round_index,
                },
            }
        else:
            output = {
                "candidate_sha256": request.metadata["candidate_sha256"],
                "review_status": (
                    "fail"
                    if self.fail_final_review and round_index == 2
                    else "pass"
                ),
                "remaining_blockers": (
                    ["still shallow"]
                    if self.fail_final_review and round_index == 2
                    else []
                ),
            }
        return ModelResponse(
            status="completed",
            provider="test_provider",
            model="test-xhigh",
            output=output,
            trace_id=f"trace_{self.calls}",
        )

    def record_health(self, response: ModelResponse) -> None:
        return None


class FlakyFormalReviewDriver(FormalReviewDriver):
    def generate_json(self, request: ModelRequest) -> ModelResponse:
        if self.calls == 0:
            self.calls += 1
            raise ProviderTransportError("temporary transport failure")
        return super().generate_json(request)


def _formal_invoke(
    gateway: FormalReviewModelGateway,
) -> object:
    candidate = {
        "source_evidence_ids": list(EVIDENCE_IDS),
        "answer": "Initial shallow candidate.",
    }
    return gateway.invoke(
        stage="formal_critic",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        evidence_ids=EVIDENCE_IDS,
        allowed_evidence_ids=EVIDENCE_IDS,
        candidate=candidate,
        instructions="Review the candidate.",
        output_schema={
            "type": "object",
            "required": [
                "candidate_sha256",
                "review_status",
                "revision_requirements",
            ],
        },
        context_created_at=NOW,
        require_critic_pass=False,
    )


def test_formal_gateway_reuses_original_permit_after_operational_failure(
    tmp_path: Path,
) -> None:
    driver = FlakyFormalReviewDriver()
    times = iter(
        (
            NOW + dt.timedelta(minutes=1),
            NOW + dt.timedelta(minutes=2),
            NOW + dt.timedelta(minutes=3),
            NOW + dt.timedelta(minutes=4),
        )
    )
    gateway = FormalReviewModelGateway(
        model_registry=ModelRegistry((driver,)),
        invocation_journal=GovernedInvocationJournal(
            tmp_path / "formal-retry.jsonl",
            KEY,
        ),
        clock=lambda: next(times),
    )

    first = _formal_invoke(gateway)
    second = _formal_invoke(gateway)

    assert first.status == "blocked_model_unavailable"
    assert second.status == "completed_validated"
    assert second.output is not None
    assert driver.calls == 2


def test_formal_gateway_replays_durable_structured_output_without_provider_call(
    tmp_path: Path,
) -> None:
    driver = FormalReviewDriver()
    journal_path = tmp_path / "formal-replay.jsonl"
    first_gateway = FormalReviewModelGateway(
        model_registry=ModelRegistry((driver,)),
        invocation_journal=GovernedInvocationJournal(journal_path, KEY),
        clock=lambda: NOW + dt.timedelta(minutes=1),
    )
    first = _formal_invoke(first_gateway)
    restarted_gateway = FormalReviewModelGateway(
        model_registry=ModelRegistry((driver,)),
        invocation_journal=GovernedInvocationJournal(journal_path, KEY),
        clock=lambda: NOW + dt.timedelta(minutes=2),
    )

    replayed = _formal_invoke(restarted_gateway)

    assert first.status == "completed_validated"
    assert replayed.status == "completed_validated"
    assert replayed.output == first.output
    assert replayed.receipt_id == first.receipt_id
    assert driver.calls == 1


def _runtime(
    tmp_path: Path,
    *,
    fail_final_review: bool = False,
) -> tuple[sqlite3.Connection, FormalRevisionExecutor, FormalReviewDriver]:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    initial = {
        "source_evidence_ids": list(EVIDENCE_IDS),
        "answer": "Initial shallow candidate.",
    }
    connection.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('artifact_1', 'analysis_run_1', 'run_1', 'topic_1', 'accepted',
                ?, '{"status":"pass","blockers":[]}', ?, NULL, ?, ?)
        """,
        (
            json.dumps(initial, sort_keys=True),
            json.dumps(list(EVIDENCE_IDS)),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    connection.commit()
    driver = FormalReviewDriver(fail_final_review=fail_final_review)
    journal = GovernedInvocationJournal(tmp_path / "formal.jsonl", KEY)
    gateway = FormalReviewModelGateway(
        model_registry=ModelRegistry((driver,)),
        invocation_journal=journal,
        clock=lambda: NOW + dt.timedelta(minutes=1),
    )
    return connection, FormalRevisionExecutor(gateway), driver


def test_executor_persists_final_revised_candidate_and_hash_atomically(
    tmp_path: Path,
) -> None:
    connection, executor, driver = _runtime(tmp_path)

    result = executor.execute(
        connection,
        artifact_id="artifact_1",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        allowed_evidence_ids=EVIDENCE_IDS,
        now=NOW,
        required_rounds=2,
    )

    assert result.status == "completed_validated"
    assert len(result.rounds) == 2
    assert driver.calls == 6
    artifact_raw, quality_raw = connection.execute(
        """
        SELECT artifact_json, quality_json
        FROM analysis_artifacts WHERE id='artifact_1'
        """
    ).fetchone()
    artifact = json.loads(artifact_raw)
    quality = json.loads(quality_raw)
    assert artifact["revision_index"] == 2
    assert _digest(artifact) == result.final_candidate_sha256
    assert quality["formal_review_final_candidate_sha256"] == _digest(artifact)
    assert connection.execute(
        """
        SELECT COUNT(*) FROM analysis_rounds
        WHERE analysis_run_id='analysis_run_1'
          AND lane_id='formal_revision_executor'
        """
    ).fetchone()[0] == 2


def test_executor_rejects_context_payload_not_bound_to_receipt(
    tmp_path: Path,
) -> None:
    connection, executor, driver = _runtime(tmp_path)

    result = executor.execute(
        connection,
        artifact_id="artifact_1",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        context_payload={
            "schema": "getinfo.formal_review_context.v1",
            "evidence": [{"id": "evidence_1", "text": "grounded source text"}],
        },
        allowed_evidence_ids=EVIDENCE_IDS,
        now=NOW,
        required_rounds=2,
    )

    assert result.status == "blocked_unverified_context"
    assert result.blockers == ("formal_review_context_receipt_mismatch",)
    assert driver.calls == 0


def test_executor_supplies_receipt_bound_evidence_context_to_every_review_stage(
    tmp_path: Path,
) -> None:
    connection, executor, driver = _runtime(tmp_path)
    context_payload = {
        "schema": "getinfo.formal_review_context.v1",
        "evidence": [
            {
                "evidence_id": "evidence_1",
                "source_url": "https://example.test/paper",
                "text": "Mechanism and measured result from the source document.",
            }
        ],
    }
    context_sha256 = _digest(context_payload)

    result = executor.execute(
        connection,
        artifact_id="artifact_1",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=context_sha256,
        context_payload=context_payload,
        allowed_evidence_ids=EVIDENCE_IDS,
        now=NOW,
        required_rounds=2,
    )

    assert result.status == "completed_validated"
    assert len(driver.requests) == 6
    assert all(
        request.metadata["context_payload_sha256"] == context_sha256
        for request in driver.requests
    )
    assert all("CONTEXT_JSON:" in request.prompt for request in driver.requests)
    assert all(
        "Mechanism and measured result from the source document." in request.prompt
        for request in driver.requests
    )


def test_caller_cannot_lower_formal_revision_policy_below_two_rounds(
    tmp_path: Path,
) -> None:
    connection, executor, driver = _runtime(tmp_path)

    result = executor.execute(
        connection,
        artifact_id="artifact_1",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        allowed_evidence_ids=EVIDENCE_IDS,
        now=NOW,
        required_rounds=1,
    )

    assert result.status == "completed_validated"
    assert len(result.rounds) == 2
    assert driver.calls == 6


def test_formal_revision_sql_uses_postgres_placeholders_for_non_sqlite() -> None:
    class PostgresConnection:
        dialect = "postgres"

    assert _sql_for(
        PostgresConnection(),
        "SELECT * FROM analysis_artifacts WHERE id=?",
    ) == "SELECT * FROM analysis_artifacts WHERE id=%s"


def test_failed_rereview_leaves_original_artifact_and_no_formal_rounds(
    tmp_path: Path,
) -> None:
    connection, executor, _driver = _runtime(
        tmp_path,
        fail_final_review=True,
    )
    original = connection.execute(
        "SELECT artifact_json FROM analysis_artifacts WHERE id='artifact_1'"
    ).fetchone()[0]

    result = executor.execute(
        connection,
        artifact_id="artifact_1",
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        allowed_evidence_ids=EVIDENCE_IDS,
        now=NOW,
        required_rounds=2,
    )

    assert result.status == "failed_quality_gate"
    assert connection.execute(
        "SELECT artifact_json FROM analysis_artifacts WHERE id='artifact_1'"
    ).fetchone()[0] == original
    assert connection.execute(
        """
        SELECT COUNT(*) FROM analysis_rounds
        WHERE lane_id='formal_revision_executor'
        """
    ).fetchone()[0] == 0
