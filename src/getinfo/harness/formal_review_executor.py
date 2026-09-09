from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from filelock import FileLock

from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry, load_capability_route
from getinfo.harness.formal_review import (
    FormalRevisionValidation,
    validate_formal_revision_chain,
)
from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    InvocationExpectation,
)
from getinfo.harness.provider_errors import (
    OperationalProviderError,
    ProviderTelemetryError,
)


def _canonical_json(value: object) -> str:
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _jsonable(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_jsonable(item) for item in value]
    return value


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _aware(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError("formal review timestamps must be timezone-aware")
    return value.astimezone(dt.UTC)


def _sql_for(connection: Any, statement: str) -> str:
    if isinstance(connection, sqlite3.Connection) or getattr(
        connection,
        "dialect",
        "",
    ) == "sqlite":
        return statement
    return statement.replace("?", "%s")


def _execute(
    connection: Any,
    statement: str,
    params: tuple[object, ...] = (),
) -> Any:
    return connection.execute(_sql_for(connection, statement), params)


@dataclass(frozen=True)
class FormalModelResult:
    status: str
    blockers: tuple[str, ...]
    output: dict[str, object] | None = None
    receipt_id: str = ""
    expectation: InvocationExpectation | None = None


@dataclass(frozen=True)
class FormalRevisionExecutionResult:
    status: str
    blockers: tuple[str, ...]
    rounds: tuple[dict[str, object], ...] = ()
    final_candidate_sha256: str = ""


class FormalReviewModelGateway:
    """Governed structured model gateway for critic/revise/re-review stages."""

    def __init__(
        self,
        *,
        model_registry: ModelRegistry,
        invocation_journal: GovernedInvocationJournal,
        requirements: CapabilityRequirements | None = None,
        routing_policy: RoutingPolicy | None = None,
        permit_ttl_seconds: float = 300.0,
        timeout_seconds: float = 240.0,
        clock: object | None = None,
    ) -> None:
        self.model_registry = model_registry
        self.invocation_journal = invocation_journal
        self.requirements = requirements or CapabilityRequirements("high")
        self.routing_policy = routing_policy or RoutingPolicy()
        self.permit_ttl_seconds = float(permit_ttl_seconds)
        self.timeout_seconds = float(timeout_seconds)
        self.gateway_id = "formal_review_model_gateway"
        self._clock = clock if callable(clock) else lambda: dt.datetime.now(dt.UTC)

    def invoke(
        self,
        *,
        stage: str,
        dossier_id: str,
        snapshot_id: str,
        snapshot_sha256: str,
        context_id: str,
        context_receipt_sha256: str,
        evidence_ids: tuple[str, ...],
        allowed_evidence_ids: tuple[str, ...],
        candidate: Mapping[str, object],
        context_payload: Mapping[str, object] | None = None,
        instructions: str,
        output_schema: Mapping[str, object],
        context_created_at: dt.datetime,
        require_critic_pass: bool,
    ) -> FormalModelResult:
        candidate_sha256 = _digest(candidate)
        context_text = (
            "\nCONTEXT_JSON: " + _canonical_json(context_payload)
            if context_payload is not None
            else ""
        )
        request = ModelRequest(
            request_id=f"{stage}_{candidate_sha256[:24]}",
            agent_id=stage,
            prompt=(
                f"{instructions}\n"
                "Preserve canonical evidence and snapshot bindings. "
                "Return JSON only.\n\n"
                f"CANDIDATE_SHA256: {candidate_sha256}\n"
                f"CANDIDATE_JSON: {_canonical_json(candidate)}"
                f"{context_text}"
            ),
            output_schema=dict(output_schema),
            timeout_seconds=self.timeout_seconds,
            no_content_log=True,
            metadata={
                "dossier_id": dossier_id,
                "snapshot_id": snapshot_id,
                "snapshot_sha256": snapshot_sha256,
                "context_id": context_id,
                "context_receipt_sha256": context_receipt_sha256,
                "evidence_ids": list(evidence_ids),
                "candidate_sha256": candidate_sha256,
                "context_payload_sha256": (
                    _digest(context_payload)
                    if context_payload is not None
                    else ""
                ),
            },
        )
        route = self.model_registry.select(
            self.requirements,
            self.routing_policy,
            request=request,
        )
        if route.status != "selected" or route.driver is None or route.capabilities is None:
            return FormalModelResult(
                "blocked_model_unavailable",
                tuple(route.blockers or ("no_compatible_model",)),
            )
        capability_sha256 = _digest(
            {
                "requirements": asdict(self.requirements),
                "selected": asdict(route.capabilities),
            }
        )
        receipt_id = "formal_invocation_" + _digest(
            {
                "stage": stage,
                "dossier_id": dossier_id,
                "snapshot_id": snapshot_id,
                "context_receipt_sha256": context_receipt_sha256,
                "candidate_sha256": candidate_sha256,
                "provider": route.capabilities.provider,
                "model": route.capabilities.model,
            }
        )[:24]
        permit_id = "permit_" + receipt_id.removeprefix("formal_invocation_")
        lock = FileLock(
            str(Path(self.invocation_journal.path))
            + f".{receipt_id}.formal.invoke.lock"
        )
        with lock:
            now = _aware(self._clock())
            permit = self.invocation_journal.get_permit(permit_id)
            if permit is None:
                permit = self.invocation_journal.issue_permit(
                    permit_id=permit_id,
                    stage=stage,
                    dossier_id=dossier_id,
                    snapshot_id=snapshot_id,
                    snapshot_sha256=snapshot_sha256,
                    context_id=context_id,
                    context_receipt_sha256=context_receipt_sha256,
                    evidence_ids=evidence_ids,
                    provider=route.capabilities.provider,
                    model=route.capabilities.model,
                    capability_contract_sha256=capability_sha256,
                    config_revision=self.model_registry.config_revision,
                    candidate_sha256=candidate_sha256,
                    context_created_at=_aware(context_created_at).isoformat(),
                    issued_at=now.isoformat(),
                    expires_at=(
                        now + dt.timedelta(seconds=self.permit_ttl_seconds)
                    ).isoformat(),
                    gateway_id=self.gateway_id,
                )
            expectation = InvocationExpectation(
                stage=stage,
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_receipt_sha256=context_receipt_sha256,
                required_evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed_evidence_ids,
                candidate_sha256=candidate_sha256,
                require_critic_pass=require_critic_pass,
                provider=permit.provider,
                model=permit.model,
                capability_contract_sha256=permit.capability_contract_sha256,
                config_revision=permit.config_revision,
                permit_id=permit.permit_id,
                context_created_at=permit.context_created_at,
                permit_issued_at=permit.issued_at,
                permit_expires_at=permit.expires_at,
                validated_at=now.isoformat(),
                gateway_id=permit.gateway_id,
            )
            existing = self.invocation_journal.resolve(receipt_id, expectation)
            if existing.status == "completed_validated":
                try:
                    replayed = self.invocation_journal.load_gateway_output(
                        receipt_id
                    )
                except (OSError, ValueError, json.JSONDecodeError):
                    replayed = None
                if replayed is not None:
                    return FormalModelResult(
                        "completed_validated",
                        (),
                        replayed,
                        receipt_id,
                        expectation,
                    )
                return FormalModelResult(
                    "blocked_unverified_invocation",
                    ("formal_model_output_not_replayable",),
                    receipt_id=receipt_id,
                    expectation=expectation,
                )
            if existing.blockers != ("invocation_receipt_missing",):
                return FormalModelResult(
                    existing.status,
                    existing.blockers,
                    receipt_id=receipt_id,
                    expectation=expectation,
                )
            try:
                prepared = self.invocation_journal.recover_gateway_output(
                    receipt_id,
                    permit,
                )
            except (OSError, ValueError, json.JSONDecodeError):
                return FormalModelResult(
                    "blocked_unverified_invocation",
                    ("formal_model_output_integrity_failed",),
                    receipt_id=receipt_id,
                    expectation=expectation,
                )
            if prepared is not None:
                prepared_receipt, prepared_output = prepared
                self.invocation_journal.append(prepared_receipt)
                validation = self.invocation_journal.resolve(
                    receipt_id,
                    expectation,
                )
                return FormalModelResult(
                    validation.status,
                    validation.blockers,
                    prepared_output,
                    receipt_id,
                    expectation,
                )
            try:
                response = route.driver.generate_json(request)
            except OperationalProviderError as exc:
                return FormalModelResult(
                    "blocked_model_unavailable",
                    (f"model_invocation_failed:{type(exc).__name__}",),
                    receipt_id=receipt_id,
                    expectation=expectation,
                )
            try:
                route.driver.record_health(response)
            except ProviderTelemetryError:
                pass
            if (
                response.provider != route.capabilities.provider
                or response.model != route.capabilities.model
            ):
                return FormalModelResult(
                    "failed_quality_gate",
                    ("model_response_identity_mismatch",),
                    receipt_id=receipt_id,
                    expectation=expectation,
                )
            output = response.output if isinstance(response.output, dict) else {}
            output_candidate = str(output.get("candidate_sha256") or "")
            review_status = str(output.get("review_status") or "")
            if output_candidate != candidate_sha256:
                critic_status = "fail"
            elif stage == "formal_critic":
                critic_status = "pass"
            elif require_critic_pass:
                critic_status = "pass" if review_status == "pass" else "fail"
            else:
                critic_status = "not_required"
            receipt = self.invocation_journal.stage_gateway_output(
                permit,
                output=dict(output),
                receipt_id=receipt_id,
                model_call_id=str(response.trace_id or request.request_id),
                status=response.status,
                fallback_used=response.fallback_used,
                critic_status=critic_status,
                candidate_sha256=candidate_sha256,
                created_at=_aware(self._clock()).isoformat(),
            )
            self.invocation_journal.append(receipt)
            validation = self.invocation_journal.resolve(receipt_id, expectation)
            return FormalModelResult(
                validation.status,
                validation.blockers,
                dict(output),
                receipt_id,
                expectation,
            )


class FormalRevisionExecutor:
    """Generate and atomically promote a governed formal revision chain."""

    def __init__(self, gateway: FormalReviewModelGateway) -> None:
        self.gateway = gateway

    @staticmethod
    def _artifact_row(connection: Any, artifact_id: str) -> Mapping[str, object]:
        cursor = _execute(
            connection,
            """
            SELECT id, analysis_run_id, topic_id, artifact_json, quality_json,
                   source_event_ids_json
            FROM analysis_artifacts WHERE id=?
            """,
            (artifact_id,),
        )
        columns = [item[0] for item in cursor.description]
        raw = cursor.fetchone()
        if raw is None:
            raise KeyError(artifact_id)
        return dict(zip(columns, raw))

    def execute(
        self,
        connection: Any,
        *,
        artifact_id: str,
        dossier_id: str,
        snapshot_id: str,
        snapshot_sha256: str,
        context_id: str,
        context_receipt_sha256: str,
        context_payload: Mapping[str, object] | None = None,
        allowed_evidence_ids: tuple[str, ...],
        now: dt.datetime,
        required_rounds: int = 2,
    ) -> FormalRevisionExecutionResult:
        if (
            context_payload is not None
            and _digest(context_payload) != context_receipt_sha256
        ):
            return FormalRevisionExecutionResult(
                "blocked_unverified_context",
                ("formal_review_context_receipt_mismatch",),
            )
        row = self._artifact_row(connection, artifact_id)
        candidate = json.loads(str(row["artifact_json"]))
        if not isinstance(candidate, dict):
            return FormalRevisionExecutionResult(
                "failed_quality_gate",
                ("formal_review_candidate_invalid",),
            )
        evidence_ids = tuple(
            dict.fromkeys(
                str(item)
                for item in candidate.get("source_evidence_ids") or ()
                if str(item)
            )
        )
        if (
            not evidence_ids
            or not set(evidence_ids).issubset(allowed_evidence_ids)
        ):
            return FormalRevisionExecutionResult(
                "blocked_missing_evidence",
                ("formal_review_evidence_outside_snapshot",),
            )
        rounds: list[dict[str, object]] = []
        enforced_rounds = max(2, int(required_rounds))
        for round_index in range(1, enforced_rounds + 1):
            critic = self.gateway.invoke(
                stage="formal_critic",
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_id=context_id,
                context_receipt_sha256=context_receipt_sha256,
                evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed_evidence_ids,
                candidate=candidate,
                context_payload=context_payload,
                instructions=(
                    "Identify concrete revision requirements for research depth, "
                    "falsifiability, evidence binding, and executable experiments."
                ),
                output_schema={
                    "type": "object",
                    "required": [
                        "candidate_sha256",
                        "review_status",
                        "revision_requirements",
                    ],
                },
                context_created_at=now,
                require_critic_pass=False,
            )
            if critic.status != "completed_validated" or critic.output is None:
                return FormalRevisionExecutionResult(
                    critic.status,
                    critic.blockers,
                    tuple(rounds),
                )
            requirements = tuple(
                str(item).strip()
                for item in critic.output.get("revision_requirements") or ()
                if str(item).strip()
            )
            if not requirements:
                return FormalRevisionExecutionResult(
                    "failed_quality_gate",
                    ("formal_critic_revision_requirements_missing",),
                    tuple(rounds),
                )
            revised = self.gateway.invoke(
                stage="formal_revise",
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_id=context_id,
                context_receipt_sha256=context_receipt_sha256,
                evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed_evidence_ids,
                candidate=candidate,
                context_payload=context_payload,
                instructions=(
                    "Revise the complete candidate to satisfy every requirement: "
                    + "; ".join(requirements)
                ),
                output_schema={
                    "type": "object",
                    "required": ["candidate_sha256", "revised_candidate"],
                },
                context_created_at=now,
                require_critic_pass=False,
            )
            revised_candidate = (
                revised.output.get("revised_candidate")
                if revised.output is not None
                else None
            )
            if (
                revised.status != "completed_validated"
                or not isinstance(revised_candidate, dict)
                or _digest(revised_candidate) == _digest(candidate)
                or tuple(revised_candidate.get("source_evidence_ids") or ())
                != evidence_ids
            ):
                return FormalRevisionExecutionResult(
                    "failed_quality_gate",
                    tuple(revised.blockers)
                    or ("formal_revised_candidate_invalid",),
                    tuple(rounds),
                )
            rereview = self.gateway.invoke(
                stage="formal_re_review",
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_id=context_id,
                context_receipt_sha256=context_receipt_sha256,
                evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed_evidence_ids,
                candidate=revised_candidate,
                context_payload=context_payload,
                instructions=(
                    "Independently re-review the revised candidate. Pass only if "
                    "all requirements are substantively satisfied."
                ),
                output_schema={
                    "type": "object",
                    "required": [
                        "candidate_sha256",
                        "review_status",
                        "remaining_blockers",
                    ],
                },
                context_created_at=now,
                require_critic_pass=True,
            )
            if rereview.status != "completed_validated":
                return FormalRevisionExecutionResult(
                    rereview.status,
                    rereview.blockers,
                    tuple(rounds),
                )
            round_id = "formal_revision_" + _digest(
                {
                    "artifact_id": artifact_id,
                    "round_index": round_index,
                    "candidate": _digest(candidate),
                    "revised": _digest(revised_candidate),
                }
            )[:24]
            rounds.append(
                {
                    "formal_revision": {
                        "round_id": round_id,
                        "candidate": candidate,
                        "candidate_sha256": _digest(candidate),
                        "critic_invocation_receipt_id": critic.receipt_id,
                        "revision_requirements": list(requirements),
                        "revised_candidate": revised_candidate,
                        "revised_candidate_sha256": _digest(revised_candidate),
                        "re_review_invocation_receipt_id": rereview.receipt_id,
                        "context_receipt_sha256": context_receipt_sha256,
                        "evidence_ids": list(evidence_ids),
                    }
                }
            )
            candidate = revised_candidate
        validation = validate_formal_revision_chain(
            initial_candidate=rounds[0]["formal_revision"]["candidate"],  # type: ignore[index]
            raw_rounds=rounds,
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            allowed_evidence_ids=allowed_evidence_ids,
            journal=self.gateway.invocation_journal,
        )
        if validation.blockers or validation.final_candidate_sha256 != _digest(candidate):
            return FormalRevisionExecutionResult(
                "failed_quality_gate",
                validation.blockers or ("formal_review_final_hash_mismatch",),
                tuple(rounds),
            )
        quality = json.loads(str(row["quality_json"] or "{}"))
        quality["formal_review_status"] = "completed_validated"
        quality["formal_review_final_candidate_sha256"] = _digest(candidate)
        quality["formal_review_round_count"] = len(rounds)
        savepoint = "task12_formal_revision"
        _execute(connection, f"SAVEPOINT {savepoint}")
        try:
            for index, raw_round in enumerate(rounds, start=1):
                formal = raw_round["formal_revision"]
                round_id = str(formal["round_id"])  # type: ignore[index]
                _execute(
                    connection,
                    """
                    INSERT INTO analysis_rounds
                      (id, analysis_run_id, topic_id, lane_id, round_index,
                       status, artifact_id, summary, raw_json, created_at)
                    VALUES (?, ?, ?, 'formal_revision_executor', ?, 'completed',
                            ?, 'governed formal revision', ?, ?)
                    """,
                    (
                        round_id,
                        str(row["analysis_run_id"]),
                        str(row["topic_id"]),
                        index,
                        artifact_id,
                        _canonical_json(raw_round),
                        _aware(now).isoformat(),
                    ),
                )
            _execute(
                connection,
                """
                UPDATE analysis_artifacts
                SET artifact_json=?, quality_json=?, updated_at=?
                WHERE id=?
                """,
                (
                    _canonical_json(candidate),
                    _canonical_json(quality),
                    _aware(now).isoformat(),
                    artifact_id,
                ),
            )
            _execute(connection, f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            _execute(connection, f"ROLLBACK TO SAVEPOINT {savepoint}")
            _execute(connection, f"RELEASE SAVEPOINT {savepoint}")
            raise
        return FormalRevisionExecutionResult(
            "completed_validated",
            (),
            tuple(rounds),
            _digest(candidate),
        )


def build_production_formal_revision_executor(
    *,
    config_path: str | Path,
    invocation_journal: GovernedInvocationJournal,
    env: Mapping[str, str] | None = None,
) -> FormalRevisionExecutor:
    """Build the production high-reasoning formal-review executor.

    Formal review is intentionally restricted to the private CPA route or the
    local Codex CLI. A configured-but-not-yet-smoked provider may attempt the
    call, but the governed invocation receipt remains mandatory for promotion.
    """

    requirements = load_capability_route(config_path, "basic_json")
    registry = ModelRegistry.from_config(
        config_path,
        env=env,
        agent_id="critic_orchestrator_agent",
    )
    gateway = FormalReviewModelGateway(
        model_registry=registry,
        invocation_journal=invocation_journal,
        requirements=requirements,
        routing_policy=RoutingPolicy(
            preferred_providers=("cpa_chatgpt", "codex"),
            allow_configured_health=True,
            allow_escalation=False,
            allow_unknown_cost=True,
        ),
        timeout_seconds=300.0,
    )
    return FormalRevisionExecutor(gateway)


__all__ = [
    "FormalModelResult",
    "FormalReviewModelGateway",
    "FormalRevisionExecutionResult",
    "FormalRevisionExecutor",
]
