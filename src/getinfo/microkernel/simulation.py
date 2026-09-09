from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import (
    EvaluationDecision,
    Observation,
    OrchestrationResult,
    ResearchContract,
    TaskGraph,
    TaskNode,
)
from getinfo.microkernel.autonomy import Capability, LeaseBroker
from getinfo.microkernel.interrupts import InterruptCandidate, InterruptRouter
from getinfo.microkernel.models import (
    CognitiveDecision,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
    to_plain_json,
)
from getinfo.microkernel.repository import (
    DecisionNotFound,
    ProcessNotFound,
    SQLMicrokernelRepository,
)
from getinfo.microkernel.runtime import (
    MicrokernelRuntime,
    OrchestrationExecutionReceipt,
)
from getinfo.microkernel.scheduler import ResearchScheduler
from getinfo.microkernel.snapshot import build_kernel_snapshot
from getinfo.microkernel.syscalls import (
    ResourceUsage,
    SyscallBroker,
    SyscallHandler,
    SyscallRequest,
    SyscallResult,
    UntargetedArgumentsSchema,
)
from getinfo.storage.migration_runner import apply_migrations
from getinfo.utils import load_data


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
BOOT_SIGNAL_PATH = (
    REPOSITORY_ROOT
    / "tests"
    / "fixtures"
    / "golden"
    / "microkernel"
    / "boot-signal.json"
)
BOOT_CONTRACT_PATH = REPOSITORY_ROOT / "contracts" / "research-microkernel-boot.yaml"
BOOT_STATE_DB_NAME = ".microkernel-boot-state.sqlite3"
_BOOT_PROBE_NAME = ".microkernel-boot-invocations.jsonl"
_BOOT_BLACKBOARD_NAME = ".microkernel-boot-blackboard"
_FIXED_NOW = "2026-07-19T12:00:00Z"
_BOOT_ACTOR_ID = "research_os.boot"
_TERMINAL_SYSCALL_OUTCOMES = frozenset({"completed", "failed"})
_WORKER_RECEIPT_EVENT = "boot.worker_receipt_persisted"
_INVOCATION_BINDING_EVENT = "boot.invocation_intent_bound"
_INVOCATION_WITNESS_SCHEMA_VERSION = 2
_CHILD_TERMINAL_STATES = frozenset(
    {
        ProcessState.BLOCKED_MISSING_EVIDENCE,
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.BLOCKED_TOOL_UNAVAILABLE,
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
        ProcessState.COMPLETED_VALIDATED,
        ProcessState.COMPLETED_WITH_GAPS,
        ProcessState.FAILED_QUALITY_GATE,
    }
)


class BootArtifactReviewError(RuntimeError):
    pass


class _LiveProviderUnavailable(RuntimeError):
    pass


class _InjectedRestart(BaseException):
    pass


class _ChildReceiptHandoff(BaseException):
    pass


class _ChildExecutionFailed(RuntimeError):
    def __init__(self, status: str, blockers: Sequence[str]) -> None:
        super().__init__(status)
        self.status = status
        self.blockers = tuple(str(item) for item in blockers)


class _InvocationWitnessError(ValueError):
    pass


class _AmbiguousInvocation(RuntimeError):
    def __init__(
        self,
        *,
        kind: str,
        request_id: str,
        occurrence_id: str,
        intent_event_sha256: str,
    ) -> None:
        super().__init__(f"unreconciled invocation occurrence: {request_id}")
        self.kind = kind
        self.request_id = request_id
        self.occurrence_id = occurrence_id
        self.intent_event_sha256 = intent_event_sha256


@dataclass(frozen=True)
class BootManifest:
    status: str
    simulation_only: bool
    event_types: tuple[str, ...]
    child_process_count: int
    critic_revision_count: int
    experiment_decision: str
    invocation_witness_sha256: str
    output_paths: tuple[str, ...]
    canonical_state_sha256: str
    duplicate_syscall_count: int
    director_invocation_count: int
    worker_invocation_count: int
    open_reservation_count: int
    root_process_id: str

    def to_payload(self) -> dict[str, object]:
        return {
            "canonical_state_sha256": self.canonical_state_sha256,
            "child_process_count": self.child_process_count,
            "critic_revision_count": self.critic_revision_count,
            "director_invocation_count": self.director_invocation_count,
            "duplicate_syscall_count": self.duplicate_syscall_count,
            "event_types": list(self.event_types),
            "experiment_decision": self.experiment_decision,
            "invocation_witness_sha256": self.invocation_witness_sha256,
            "open_reservation_count": self.open_reservation_count,
            "output_paths": list(self.output_paths),
            "root_process_id": self.root_process_id,
            "schema_version": 1,
            "simulation_only": self.simulation_only,
            "status": self.status,
            "worker_invocation_count": self.worker_invocation_count,
        }


@dataclass(frozen=True)
class _ChildSpec:
    role: str
    process_id: str
    process_type: str
    objective: str
    dependency_roles: tuple[str, ...]


@dataclass(frozen=True)
class _InvocationOutcome:
    result: dict[str, Any]
    occurrence_id: str
    intent_event_sha256: str
    result_event_sha256: str


@dataclass(frozen=True)
class _InvocationIdentity:
    kind: str
    process_id: str
    request_id: str
    root_process_id: str
    run_id: str
    witness_generation_id: str

    def to_payload(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "process_id": self.process_id,
            "request_id": self.request_id,
            "root_process_id": self.root_process_id,
            "run_id": self.run_id,
            "witness_generation_id": self.witness_generation_id,
        }


@dataclass(frozen=True)
class _InvocationIntentBinding:
    identity: _InvocationIdentity
    occurrence_id: str
    intent_sequence_no: int
    intent_cardinality: int
    witness_event_cardinality: int
    intent_head_sha256: str

    def to_payload(self) -> dict[str, object]:
        return {
            **self.identity.to_payload(),
            "intent_cardinality": self.intent_cardinality,
            "intent_head_sha256": self.intent_head_sha256,
            "intent_sequence_no": self.intent_sequence_no,
            "occurrence_id": self.occurrence_id,
            "schema_version": 1,
            "witness_event_cardinality": self.witness_event_cardinality,
        }


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        handle.write(text)
        handle.flush()
        temporary = Path(handle.name)
    os.replace(temporary, path)


def _write_json(path: Path, payload: object) -> None:
    _atomic_write_text(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def _validated_invocation_events(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise _InvocationWitnessError("invocation witness has no events")
    previous_hash = ""
    intents: dict[str, dict[str, Any]] = {}
    results: set[str] = set()
    validated: list[dict[str, Any]] = []
    common_fields = {
        "event_sha256",
        "event_type",
        "kind",
        "occurrence_id",
        "previous_event_sha256",
        "process_id",
        "request_id",
        "root_process_id",
        "run_id",
        "schema_version",
        "sequence_no",
        "witness_generation_id",
    }
    identity_fields = {
        "kind",
        "process_id",
        "request_id",
        "root_process_id",
        "run_id",
        "witness_generation_id",
    }
    for expected_sequence, item in enumerate(value, start=1):
        if not isinstance(item, Mapping):
            raise _InvocationWitnessError("invocation witness event is not an object")
        event = dict(item)
        event_type = event.get("event_type")
        expected_fields = (
            common_fields
            if event_type == "invocation.intent"
            else common_fields | {"result", "result_sha256"}
        )
        if event_type not in {"invocation.intent", "invocation.result"}:
            raise _InvocationWitnessError("invocation witness event type is invalid")
        if set(event) != expected_fields:
            raise _InvocationWitnessError("invocation witness event fields are invalid")
        if (
            event.get("schema_version") != _INVOCATION_WITNESS_SCHEMA_VERSION
            or isinstance(event.get("sequence_no"), bool)
            or event.get("sequence_no") != expected_sequence
            or event.get("previous_event_sha256") != previous_hash
        ):
            raise _InvocationWitnessError("invocation witness chain is invalid")
        payload = {
            name: field_value
            for name, field_value in event.items()
            if name != "event_sha256"
        }
        if event.get("event_sha256") != _sha256(payload):
            raise _InvocationWitnessError("invocation witness event hash mismatch")
        kind = event.get("kind")
        occurrence_id = event.get("occurrence_id")
        if kind not in {"director", "worker"}:
            raise _InvocationWitnessError("invocation witness kind is invalid")
        if (
            not isinstance(occurrence_id, str)
            or not occurrence_id
            or any(
                not isinstance(event.get(name), str) or not event.get(name)
                for name in identity_fields - {"kind"}
            )
        ):
            raise _InvocationWitnessError("invocation witness identity is invalid")
        if event_type == "invocation.intent":
            if occurrence_id in intents:
                raise _InvocationWitnessError(
                    "invocation witness occurrence identity is duplicated"
                )
            intents[occurrence_id] = event
        else:
            intent = intents.get(occurrence_id)
            result = event.get("result")
            if (
                intent is None
                or occurrence_id in results
                or any(intent.get(name) != event.get(name) for name in identity_fields)
            ):
                raise _InvocationWitnessError(
                    "invocation result has no unique matching intent"
                )
            if not isinstance(result, Mapping):
                raise _InvocationWitnessError("invocation result is not an object")
            result = dict(result)
            if event.get("result_sha256") != _sha256(result):
                raise _InvocationWitnessError("invocation result hash mismatch")
            event["result"] = result
            results.add(occurrence_id)
        validated.append(event)
        previous_hash = str(event["event_sha256"])
    return validated


def _invocation_occurrences(
    events: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    result_by_occurrence = {
        str(event["occurrence_id"]): event
        for event in events
        if event.get("event_type") == "invocation.result"
    }
    occurrences: list[dict[str, Any]] = []
    for event in events:
        if event.get("event_type") != "invocation.intent":
            continue
        occurrence_id = str(event["occurrence_id"])
        result_event = result_by_occurrence.get(occurrence_id)
        occurrence = {
            "intent_event_sha256": event["event_sha256"],
            "kind": event["kind"],
            "occurrence_id": occurrence_id,
            "process_id": event["process_id"],
            "request_id": event["request_id"],
            "root_process_id": event["root_process_id"],
            "run_id": event["run_id"],
            "state": (
                "result_persisted"
                if result_event is not None
                else "unknown_external_outcome"
            ),
            "witness_generation_id": event["witness_generation_id"],
        }
        if result_event is not None:
            occurrence.update(
                {
                    "result_event_sha256": result_event["event_sha256"],
                    "result_sha256": result_event["result_sha256"],
                }
            )
        occurrences.append(occurrence)
    return occurrences


def _invocation_witness_projection(
    events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    plain_events = [dict(event) for event in events]
    witness_payload = {
        "events": plain_events,
        "schema_version": _INVOCATION_WITNESS_SCHEMA_VERSION,
    }
    return {
        **witness_payload,
        "occurrences": _invocation_occurrences(plain_events),
        "witness_sha256": _sha256(witness_payload),
    }


class _ProbeCounter:
    """Append-only witness for each physical director and worker invocation."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read_events(self, *, required: bool) -> list[dict[str, Any]]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            if required:
                raise _InvocationWitnessError(
                    "invocation witness is missing"
                ) from exc
            return []
        except OSError as exc:
            raise _InvocationWitnessError("invocation witness is unreadable") from exc
        try:
            rows = [json.loads(line) for line in text.splitlines()]
        except json.JSONDecodeError as exc:
            raise _InvocationWitnessError("invocation witness is malformed") from exc
        return _validated_invocation_events(rows)

    def _append(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        events = self._read_events(required=False)
        event = {
            **dict(payload),
            "previous_event_sha256": (
                str(events[-1]["event_sha256"]) if events else ""
            ),
            "schema_version": _INVOCATION_WITNESS_SCHEMA_VERSION,
            "sequence_no": len(events) + 1,
        }
        event["event_sha256"] = _sha256(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical_json(event) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return event

    @staticmethod
    def _outcome_from_events(
        events: Sequence[Mapping[str, Any]],
        *,
        identity: _InvocationIdentity,
    ) -> _InvocationOutcome | None:
        intents = [
            event
            for event in events
            if event.get("event_type") == "invocation.intent"
            and event.get("kind") == identity.kind
            and event.get("request_id") == identity.request_id
        ]
        if not intents:
            return None
        if len(intents) != 1:
            raise _InvocationWitnessError(
                "invocation witness has duplicate raw occurrences"
            )
        intent = intents[0]
        if any(
            intent.get(name) != value
            for name, value in identity.to_payload().items()
        ):
            raise _InvocationWitnessError(
                "invocation witness repository identity mismatch"
            )
        occurrence_id = str(intent["occurrence_id"])
        results = [
            event
            for event in events
            if event.get("event_type") == "invocation.result"
            and event.get("occurrence_id") == occurrence_id
        ]
        if not results:
            raise _AmbiguousInvocation(
                kind=identity.kind,
                request_id=identity.request_id,
                occurrence_id=occurrence_id,
                intent_event_sha256=str(intent["event_sha256"]),
            )
        if len(results) != 1:
            raise _InvocationWitnessError(
                "invocation witness has duplicate terminal results"
            )
        result_event = results[0]
        return _InvocationOutcome(
            result=dict(result_event["result"]),
            occurrence_id=occurrence_id,
            intent_event_sha256=str(intent["event_sha256"]),
            result_event_sha256=str(result_event["event_sha256"]),
        )

    def dispatch(
        self,
        identity: _InvocationIdentity,
        invoke: Callable[[], Mapping[str, Any]],
        *,
        bind_intent: Callable[[_InvocationIntentBinding], None],
        after_invoke: Callable[[], None] | None = None,
    ) -> _InvocationOutcome:
        if identity.kind not in {"director", "worker"}:
            raise ValueError("unknown probe kind")
        events = self._read_events(required=False)
        stored = self._outcome_from_events(
            events,
            identity=identity,
        )
        if stored is not None:
            return stored
        occurrence_ordinal = 1 + sum(
            1
            for event in events
            if event.get("event_type") == "invocation.intent"
            and event.get("kind") == identity.kind
            and event.get("request_id") == identity.request_id
        )
        occurrence_id = (
            f"occurrence:{identity.kind}:{identity.request_id}:"
            f"{occurrence_ordinal}"
        )
        intent = self._append(
            {
                **identity.to_payload(),
                "event_type": "invocation.intent",
                "occurrence_id": occurrence_id,
            }
        )
        bind_intent(
            _InvocationIntentBinding(
                identity=identity,
                occurrence_id=occurrence_id,
                intent_sequence_no=int(intent["sequence_no"]),
                intent_cardinality=sum(
                    1
                    for event in (*events, intent)
                    if event.get("event_type") == "invocation.intent"
                ),
                witness_event_cardinality=int(intent["sequence_no"]),
                intent_head_sha256=str(intent["event_sha256"]),
            )
        )
        result = dict(invoke())
        if after_invoke is not None:
            after_invoke()
        result_event = self._append(
            {
                **identity.to_payload(),
                "event_type": "invocation.result",
                "occurrence_id": occurrence_id,
                "result": result,
                "result_sha256": _sha256(result),
            }
        )
        return _InvocationOutcome(
            result=result,
            occurrence_id=occurrence_id,
            intent_event_sha256=str(intent["event_sha256"]),
            result_event_sha256=str(result_event["event_sha256"]),
        )

    def outcome(self, identity: _InvocationIdentity) -> _InvocationOutcome | None:
        if identity.kind not in {"director", "worker"}:
            raise ValueError("unknown probe kind")
        return self._outcome_from_events(
            self._read_events(required=False),
            identity=identity,
        )

    def events(self, *, required: bool) -> list[dict[str, Any]]:
        return self._read_events(required=required)

    def has_occurrence(self, kind: str, request_id: str) -> bool:
        return any(
            event.get("event_type") == "invocation.intent"
            and event.get("kind") == kind
            and event.get("request_id") == request_id
            for event in self._read_events(required=False)
        )

    def count(self, kind: str) -> int:
        if kind not in {"director", "worker"}:
            raise ValueError("unknown probe kind")
        return sum(
            1
            for event in self._read_events(required=False)
            if event.get("event_type") == "invocation.intent"
            and event.get("kind") == kind
        )

    def request_ids(self, kind: str) -> tuple[str, ...]:
        if kind not in {"director", "worker"}:
            raise ValueError("unknown probe kind")
        return tuple(
            str(event["request_id"])
            for event in self._read_events(required=False)
            if event.get("event_type") == "invocation.intent"
            and event.get("kind") == kind
        )

    def snapshot(self, *, required: bool) -> dict[str, Any] | None:
        if not self.path.exists() and not required:
            return None
        events = self._read_events(required=required)
        return _invocation_witness_projection(events)


class _LeaseIdFactory:
    def __init__(self, repository: SQLMicrokernelRepository) -> None:
        rows = repository._read_all("SELECT id FROM autonomy_leases")
        indexes = [
            int(match.group(1))
            for row in rows
            if (match := re.fullmatch(r"lease_boot_(\d+)", str(row["id"])))
        ]
        self.index = max(indexes, default=0)

    def __call__(self) -> str:
        self.index += 1
        return f"lease_boot_{self.index:02d}"


def _open_repository(root: Path) -> tuple[sqlite3.Connection, SQLMicrokernelRepository]:
    connection = sqlite3.connect(root / BOOT_STATE_DB_NAME)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    apply_migrations(connection)
    return connection, SQLMicrokernelRepository(
        connection,
        dialect="sqlite",
        syscall_integrity_key=b"research-os-boot-simulation-key-v1",
    )


def _load_signal() -> dict[str, Any]:
    value = json.loads(BOOT_SIGNAL_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("boot signal fixture must be an object")
    required = {
        "dossier_id",
        "evidence_ids",
        "experiment",
        "questions",
        "signal_id",
        "simulation_only",
        "title",
    }
    if not required <= set(value):
        raise ValueError("boot signal fixture fields are incomplete")
    if value.get("simulation_only") is not True:
        raise ValueError("boot signal fixture must be simulation_only")
    experiment = value.get("experiment")
    if not isinstance(experiment, dict):
        raise ValueError("boot experiment fixture must be an object")
    observations = experiment.get("raw_observations")
    if not isinstance(observations, list) or len(observations) < 3:
        raise ValueError("boot experiment must lock raw observations")
    return value


def _load_contract() -> dict[str, Any]:
    value = load_data(BOOT_CONTRACT_PATH)
    if value.get("schema_version") != 1:
        raise ValueError("unsupported boot contract schema")
    artifacts = value.get("artifacts")
    if not isinstance(artifacts, list) or set(artifacts) != {
        "microkernel-boot-manifest.json",
        "microkernel-process-tree.json",
        "microkernel-timeline.jsonl",
        "microkernel-boot-report.md",
    }:
        raise ValueError("boot contract artifact set is invalid")
    witness = value.get("invocation_witness")
    required_binding_fields = {
        "intent_cardinality",
        "intent_head_sha256",
        "intent_sequence_no",
        "process_id",
        "request_id",
        "root_process_id",
        "run_id",
        "witness_event_cardinality",
        "witness_generation_id",
    }
    if (
        not isinstance(witness, dict)
        or witness.get("schema_version") != _INVOCATION_WITNESS_SCHEMA_VERSION
        or witness.get("pre_invocation_repository_binding_required") is not True
        or witness.get("repository_binding_event") != _INVOCATION_BINDING_EVENT
        or set(witness.get("repository_binding_fields", ()))
        != required_binding_fields
        or witness.get("unbound_prefix_recovery") != "fail_closed"
    ):
        raise ValueError("boot invocation witness binding contract is invalid")
    _child_specs(value)
    return value


def _child_specs(contract: Mapping[str, Any]) -> tuple[_ChildSpec, ...]:
    rows = contract.get("child_processes")
    if not isinstance(rows, list) or not rows:
        raise ValueError("boot contract requires child processes")
    specs: list[_ChildSpec] = []
    known_roles: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("boot child process contract must be an object")
        dependencies = row.get("depends_on", [])
        if not isinstance(dependencies, list) or any(
            not isinstance(item, str) or item not in known_roles
            for item in dependencies
        ):
            raise ValueError("boot child dependencies must reference prior roles")
        values = {
            name: row.get(name)
            for name in ("role", "process_id", "process_type", "objective")
        }
        if any(not isinstance(item, str) or not item.strip() for item in values.values()):
            raise ValueError("boot child process fields must be nonempty strings")
        role = str(values["role"])
        if role in known_roles:
            raise ValueError("boot child roles must be unique")
        known_roles.add(role)
        specs.append(
            _ChildSpec(
                role=role,
                process_id=str(values["process_id"]),
                process_type=str(values["process_type"]),
                objective=str(values["objective"]),
                dependency_roles=tuple(dependencies),
            )
        )
    required_roles = {
        "artifact_review",
        "critic",
        "evidence_analyst",
        "experiment",
        "followup_research",
        "system_improvement",
    }
    if {spec.role for spec in specs} != required_roles:
        raise ValueError("boot contract child roles are incomplete")
    return tuple(specs)


def _crash_injection_points(contract: Mapping[str, Any]) -> frozenset[str]:
    boundaries = (
        "before_dispatch",
        "after_invoke_return_before_result_persist",
        "after_dispatch",
        "before_receipt_persist",
        "after_receipt_persist",
    )
    return frozenset(
        {
            "child.requested",
            *(f"director.{boundary}" for boundary in boundaries),
            *(
                f"worker.{spec.role}.{boundary}"
                for spec in _child_specs(contract)
                for boundary in boundaries
            ),
        }
    )


def _inject_restart(configured: str | None, point: str) -> None:
    if configured == point:
        raise _InjectedRestart(point)


def _fixture_observations(signal: Mapping[str, Any]) -> list[dict[str, str]]:
    experiment = signal["experiment"]
    if not isinstance(experiment, Mapping):
        raise ValueError("boot experiment fixture is invalid")
    rows = experiment.get("raw_observations")
    if not isinstance(rows, list):
        raise ValueError("boot raw observations are invalid")
    observations: list[dict[str, str]] = []
    required = {
        "chunk_id",
        "evidence_id",
        "observation_id",
        "source_ref",
        "text",
    }
    for row in rows:
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError("boot raw observation fields are invalid")
        if any(not isinstance(row[name], str) or not row[name].strip() for name in required):
            raise ValueError("boot raw observation values must be nonempty strings")
        observations.append({name: str(row[name]) for name in sorted(required)})
    return observations


def _observation(signal: Mapping[str, Any], evidence_id: str) -> Observation:
    row = next(
        item
        for item in _fixture_observations(signal)
        if item["evidence_id"] == evidence_id
    )
    return Observation(
        dossier_id=str(signal["dossier_id"]),
        observation_id=row["observation_id"],
        evidence_ids=(row["evidence_id"],),
        chunk_id=row["chunk_id"],
        text=row["text"],
        source_ref=row["source_ref"],
    )


def _seed_blackboard(blackboard: ResearchBlackboard, signal: Mapping[str, Any]) -> None:
    snapshot = blackboard.snapshot(str(signal["dossier_id"]))
    existing = {item.observation_id for item in snapshot.observations}
    evidence_ids = signal.get("evidence_ids")
    if not isinstance(evidence_ids, list):
        raise ValueError("boot signal evidence_ids must be a list")
    for evidence_id in evidence_ids:
        observation = _observation(signal, str(evidence_id))
        if observation.observation_id not in existing:
            blackboard.append_observation(observation)


def _live_provider_ready() -> bool:
    from getinfo.intelligence import ai_agents

    env = dict(os.environ)
    agent_ids = (
        "neutral_frontier_researcher_baseline",
        "expert_lens_cross_debate_critic",
    )
    for agent_id in agent_ids:
        route = ai_agents._agent_route(agent_id, env)
        chain = ai_agents._provider_chain(route)
        if not any(ai_agents._provider_available(provider, env) for provider in chain):
            return False
    return True


def _forbidden_live_output(value: object) -> bool:
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in {"simulation_only", "_simulation_only"}:
                return True
            if normalized in {
                "manifest_origin",
                "mode",
                "origin",
                "output_origin",
                "provider",
                "provenance",
                "source_type",
            } and str(item).strip().lower() in {
                "fixture",
                "fallback",
                "simulation",
                "synthetic",
            }:
                return True
            if _forbidden_live_output(item):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(_forbidden_live_output(item) for item in value)
    return False


def _validate_live_model_output(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("live model output must be an object")
    if _forbidden_live_output(value):
        raise ValueError("live model output has a forbidden simulation origin")
    ai = value.get("_ai")
    if not isinstance(ai, Mapping):
        raise ValueError("live model output is missing provider provenance")
    status = ai.get("status")
    if status != "pass" and isinstance(status, str) and status:
        raise _LiveProviderUnavailable("blocked_model_unavailable")
    if status != "pass":
        raise ValueError("live model output is missing passing provider status")
    for name in ("provider", "model"):
        item = ai.get(name)
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"live model output is missing provider {name}")
    if value.get("_live_fallback") is True:
        raise _LiveProviderUnavailable("blocked_model_unavailable")
    return value


def _persisted_director_mode(snapshot: Mapping[str, object]) -> str | None:
    decisions = snapshot.get("cognitive_decisions")
    if not isinstance(decisions, list):
        return None
    for decision in decisions:
        if not isinstance(decision, dict):
            continue
        if decision.get("operation") != "director.workflow_planned":
            continue
        raw = decision.get("raw")
        output = raw.get("model_output") if isinstance(raw, dict) else None
        if not isinstance(output, Mapping):
            raise BootArtifactReviewError("persisted director output is missing")
        return "simulation" if _forbidden_live_output(output) else "live"
    return None


def _invoke_live_model(
    *,
    operation: str,
    signal: Mapping[str, Any],
    artifact_dir: Path,
    evidence_pack: dict[str, Any],
) -> dict[str, Any]:
    from getinfo.intelligence.ai_agents import run_ai_json_agent

    if operation == "director":
        agent_id = "neutral_frontier_researcher_baseline"
        task = (
            "Plan a bounded Research OS workflow for the supplied signal. "
            "Preserve the baseline and include a critic pass."
        )
        output_contract = {
            "type": "object",
            "required": ["objective", "workflow_summary", "bounded_questions"],
            "properties": {
                "objective": {"type": "string", "minLength": 1},
                "workflow_summary": {"type": "string", "minLength": 1},
                "bounded_questions": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "string", "minLength": 1},
                },
            },
            "additionalProperties": True,
        }
    elif operation == "critic":
        agent_id = "expert_lens_cross_debate_critic"
        task = (
            "Find exactly one bounded evidence gap. Request only the locked "
            "mechanism evidence ID and phrase the follow-up as one question."
        )
        output_contract = {
            "type": "object",
            "required": [
                "bounded_follow_up_question",
                "gap_summary",
                "requested_evidence_id",
            ],
            "properties": {
                "bounded_follow_up_question": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 180,
                },
                "gap_summary": {"type": "string", "minLength": 1},
                "requested_evidence_id": {
                    "type": "string",
                    "const": "evidence_boot_mechanism",
                },
            },
            "additionalProperties": True,
        }
    else:
        raise ValueError("unknown live model operation")
    value = run_ai_json_agent(
        agent_id=agent_id,
        task=task,
        evidence_pack=evidence_pack,
        output_contract=output_contract,
        artifact_dir=artifact_dir,
        run_id=f"microkernel_boot_{operation}",
        mode="dynamic",
        fallback={"_live_fallback": True},
        timeout=120.0,
    )
    return _validate_live_model_output(value)


def _priority() -> PriorityVector:
    return PriorityVector(
        expected_information_gain=0.95,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.9,
        urgency=0.8,
        evidence_gap_value=0.95,
        expected_cost_and_risk=0.25,
    )


def _find_root_process(repository: SQLMicrokernelRepository) -> ResearchProcess | None:
    rows = repository._read_all(
        """
        SELECT id FROM research_processes
        WHERE dossier_id = ? AND parent_process_id IS NULL
        ORDER BY id
        """,
        ("dossier_microkernel_boot",),
    )
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("boot state contains multiple root processes")
    return repository.get_process(str(rows[0]["id"]))


def _witness_generation_id(root_process_id: str) -> str:
    digest = _sha256(
        {
            "contract_id": "contract_research_microkernel_boot",
            "root_process_id": root_process_id,
            "witness_schema_version": _INVOCATION_WITNESS_SCHEMA_VERSION,
        }
    )
    return f"witness_generation_{digest}"


def _process_run_id(process: ResearchProcess) -> str:
    checkpoint = to_plain_json(process.checkpoint)
    if not isinstance(checkpoint, dict):
        raise _InvocationWitnessError("process checkpoint cannot bind witness run")
    persisted = checkpoint.get("orchestration_run_id")
    if isinstance(persisted, str) and persisted:
        return persisted
    attempt_number = (
        process.attempts
        if process.state is ProcessState.RUNNING and process.attempts > 0
        else process.attempts + 1
    )
    suffix = (
        process.id[len("process_") :]
        if process.id.startswith("process_")
        and len(process.id) > len("process_")
        else hashlib.sha256(process.id.encode("utf-8")).hexdigest()[:20]
    )
    return (
        f"run_{suffix}"
        if attempt_number == 1
        else f"run_{suffix}_{attempt_number}"
    )


def _invocation_identity(
    *,
    root_process: ResearchProcess,
    process: ResearchProcess,
    kind: str,
    request_id: str,
) -> _InvocationIdentity:
    if kind == "director":
        if process.id != root_process.id or request_id != "request_boot_director":
            raise _InvocationWitnessError("director witness process binding is invalid")
    elif kind == "worker":
        raw = to_plain_json(process.raw)
        durable_request_id = (
            raw.get("durable_request_id") if isinstance(raw, dict) else None
        )
        if (
            process.parent_process_id != root_process.id
            or durable_request_id != request_id
        ):
            raise _InvocationWitnessError("worker witness process binding is invalid")
    else:
        raise _InvocationWitnessError("invocation witness kind is invalid")
    return _InvocationIdentity(
        kind=kind,
        process_id=process.id,
        request_id=request_id,
        root_process_id=root_process.id,
        run_id=_process_run_id(process),
        witness_generation_id=_witness_generation_id(root_process.id),
    )


def _validated_invocation_binding(value: object) -> _InvocationIntentBinding:
    if not isinstance(value, Mapping):
        raise _InvocationWitnessError("invocation repository binding is not an object")
    payload = dict(value)
    expected_fields = {
        "intent_cardinality",
        "intent_head_sha256",
        "intent_sequence_no",
        "kind",
        "occurrence_id",
        "process_id",
        "request_id",
        "root_process_id",
        "run_id",
        "schema_version",
        "witness_event_cardinality",
        "witness_generation_id",
    }
    if set(payload) != expected_fields or payload.get("schema_version") != 1:
        raise _InvocationWitnessError("invocation repository binding fields are invalid")
    text_fields = expected_fields - {
        "intent_cardinality",
        "intent_sequence_no",
        "schema_version",
        "witness_event_cardinality",
    }
    if any(
        not isinstance(payload.get(name), str) or not payload.get(name)
        for name in text_fields
    ):
        raise _InvocationWitnessError("invocation repository binding identity is invalid")
    number_fields = (
        "intent_cardinality",
        "intent_sequence_no",
        "witness_event_cardinality",
    )
    if any(
        isinstance(payload.get(name), bool)
        or not isinstance(payload.get(name), int)
        or int(payload[name]) <= 0
        for name in number_fields
    ):
        raise _InvocationWitnessError(
            "invocation repository binding cardinality is invalid"
        )
    if (
        payload["kind"] not in {"director", "worker"}
        or payload["intent_sequence_no"] != payload["witness_event_cardinality"]
        or payload["intent_cardinality"] > payload["witness_event_cardinality"]
        or not re.fullmatch(r"[0-9a-f]{64}", str(payload["intent_head_sha256"]))
    ):
        raise _InvocationWitnessError("invocation repository binding is invalid")
    return _InvocationIntentBinding(
        identity=_InvocationIdentity(
            kind=str(payload["kind"]),
            process_id=str(payload["process_id"]),
            request_id=str(payload["request_id"]),
            root_process_id=str(payload["root_process_id"]),
            run_id=str(payload["run_id"]),
            witness_generation_id=str(payload["witness_generation_id"]),
        ),
        occurrence_id=str(payload["occurrence_id"]),
        intent_sequence_no=int(payload["intent_sequence_no"]),
        intent_cardinality=int(payload["intent_cardinality"]),
        witness_event_cardinality=int(payload["witness_event_cardinality"]),
        intent_head_sha256=str(payload["intent_head_sha256"]),
    )


def _repository_invocation_bindings(
    repository: SQLMicrokernelRepository,
) -> list[_InvocationIntentBinding]:
    rows = repository._read_all(
        """
        SELECT DISTINCT process_id
        FROM research_process_events
        WHERE event_type = ?
        ORDER BY process_id
        """,
        (_INVOCATION_BINDING_EVENT,),
    )
    bindings: list[_InvocationIntentBinding] = []
    for row in rows:
        process_id = str(row["process_id"])
        for event in repository.list_events(process_id):
            if event.event_type != _INVOCATION_BINDING_EVENT:
                continue
            binding = _validated_invocation_binding(to_plain_json(event.payload))
            if binding.identity.process_id != process_id:
                raise _InvocationWitnessError(
                    "invocation repository binding process mismatch"
                )
            bindings.append(binding)
    return sorted(bindings, key=lambda item: item.intent_sequence_no)


def _validate_witness_binding_prefix(
    witness_events: Sequence[Mapping[str, Any]],
    bindings: Sequence[_InvocationIntentBinding],
) -> None:
    intents = [
        event
        for event in witness_events
        if event.get("event_type") == "invocation.intent"
    ]
    if len(intents) != len(bindings):
        raise _InvocationWitnessError(
            "invocation witness intent cardinality is not repository bound"
        )
    seen_occurrences: set[str] = set()
    for expected_cardinality, binding in enumerate(bindings, start=1):
        sequence_index = binding.intent_sequence_no - 1
        if sequence_index >= len(witness_events):
            raise _InvocationWitnessError(
                "invocation witness is shorter than repository binding"
            )
        intent = witness_events[sequence_index]
        expected_identity = binding.identity.to_payload()
        if (
            intent.get("event_type") != "invocation.intent"
            or binding.intent_cardinality != expected_cardinality
            or binding.witness_event_cardinality != binding.intent_sequence_no
            or sum(
                1
                for event in witness_events[: binding.intent_sequence_no]
                if event.get("event_type") == "invocation.intent"
            )
            != binding.intent_cardinality
            or intent.get("occurrence_id") != binding.occurrence_id
            or intent.get("event_sha256") != binding.intent_head_sha256
            or any(
                intent.get(name) != value
                for name, value in expected_identity.items()
            )
        ):
            raise _InvocationWitnessError(
                "invocation witness prefix does not match repository binding"
            )
        if binding.occurrence_id in seen_occurrences:
            raise _InvocationWitnessError(
                "invocation repository binding occurrence is duplicated"
            )
        seen_occurrences.add(binding.occurrence_id)


def _validate_binding_process_identities(
    repository: SQLMicrokernelRepository,
    root_process: ResearchProcess,
    bindings: Sequence[_InvocationIntentBinding],
) -> None:
    for binding in bindings:
        try:
            process = repository.get_process(binding.identity.process_id)
        except ProcessNotFound as exc:
            raise _InvocationWitnessError(
                "invocation repository binding process is missing"
            ) from exc
        expected = _invocation_identity(
            root_process=root_process,
            process=process,
            kind=binding.identity.kind,
            request_id=binding.identity.request_id,
        )
        if binding.identity != expected:
            raise _InvocationWitnessError(
                "invocation witness generation/root/process/run binding mismatch"
            )


def _validate_repository_witness_binding(
    repository: SQLMicrokernelRepository,
    probe: _ProbeCounter,
    root_process: ResearchProcess | None,
) -> None:
    bindings = _repository_invocation_bindings(repository)
    if root_process is None:
        if bindings or probe.path.exists():
            raise _InvocationWitnessError(
                "invocation witness prefix has no repository root binding"
            )
        return
    if not bindings:
        if probe.path.exists():
            raise _InvocationWitnessError(
                "invocation witness prefix has no durable repository binding"
            )
        return
    witness_events = probe.events(required=True)
    _validate_witness_binding_prefix(witness_events, bindings)
    _validate_binding_process_identities(repository, root_process, bindings)


def _persist_invocation_binding(
    repository: SQLMicrokernelRepository,
    probe: _ProbeCounter,
    binding: _InvocationIntentBinding,
) -> None:
    root_process = _find_root_process(repository)
    if root_process is None:
        raise _InvocationWitnessError(
            "invocation intent cannot be authorized without a repository root"
        )
    existing = _repository_invocation_bindings(repository)
    _validate_binding_process_identities(repository, root_process, (*existing, binding))
    matching = [
        item
        for item in existing
        if item.identity.kind == binding.identity.kind
        and item.identity.request_id == binding.identity.request_id
    ]
    if matching:
        if len(matching) != 1 or matching[0] != binding:
            raise _InvocationWitnessError(
                "durable invocation binding conflicts with witness intent"
            )
        return
    witness_events = probe.events(required=True)
    prospective = sorted((*existing, binding), key=lambda item: item.intent_sequence_no)
    _validate_witness_binding_prefix(witness_events, prospective)
    repository.append_event(
        binding.identity.process_id,
        event_type=_INVOCATION_BINDING_EVENT,
        actor_type="system",
        actor_id=_BOOT_ACTOR_ID,
        payload=binding.to_payload(),
        created_at=_FIXED_NOW,
    )


def _initialize_root_process(
    repository: SQLMicrokernelRepository,
    lease_broker: LeaseBroker,
    signal: Mapping[str, Any],
) -> ResearchProcess:
    existing = _find_root_process(repository)
    if existing is not None:
        return existing
    payload = {
        "evidence_ids": list(signal["evidence_ids"]),
        "objective": str(signal["title"]),
        "questions": list(signal["questions"]),
        "requested_by_user": True,
        "signal_id": str(signal["signal_id"]),
        "simulation_only": True,
        "title": str(signal["title"]),
    }
    routed = InterruptRouter(repository, now=lambda: _FIXED_NOW).route(
        InterruptCandidate(
            interrupt_type="research_signal",
            source_ref=f"fixture:{signal['signal_id']}",
            priority=_priority(),
            payload=payload,
            dossier_id=str(signal["dossier_id"]),
        )
    )
    admitted = ResearchScheduler(repository, now=lambda: _FIXED_NOW).admit_interrupt(
        routed.interrupt.id
    )
    process = admitted.process
    lease = lease_broker.issue_frontier_lease(
        principal="runtime_research_os_boot",
        purpose=f"Research OS boot process {process.id}",
        dossier_ids=(process.dossier_id,),
        rollback_anchor=None,
        max_model_cost_usd=process.budget.max_model_cost_usd,
        max_compute_cost_usd=process.budget.max_compute_cost_usd,
        max_wall_seconds=process.budget.max_wall_seconds,
        capabilities=(Capability.CONTEXT_REQUEST, Capability.WORKFLOW_SPAWN),
        privacy_scopes=("public",),
    )
    return repository.update_process(
        replace(process, autonomy_lease_id=lease.id, updated_at=_FIXED_NOW),
        expected_version=process.version,
        event_type="boot.root_lease_bound",
        actor_id=_BOOT_ACTOR_ID,
        event_payload={"lease_id": lease.id},
    )


def _append_event_once(
    repository: SQLMicrokernelRepository,
    process_id: str,
    event_type: str,
    payload: Mapping[str, Any],
) -> bool:
    if any(event.event_type == event_type for event in repository.list_events(process_id)):
        return False
    repository.append_event(
        process_id,
        event_type=event_type,
        actor_type="system",
        actor_id=_BOOT_ACTOR_ID,
        payload=payload,
        created_at=_FIXED_NOW,
    )
    return True


def _append_decision_once(
    repository: SQLMicrokernelRepository,
    decision: CognitiveDecision,
) -> None:
    try:
        repository.get_decision(decision.id)
    except DecisionNotFound:
        repository.append_decision(decision)


class _BootDirector:
    def __init__(
        self,
        *,
        repository: SQLMicrokernelRepository,
        signal: Mapping[str, Any],
        probe: _ProbeCounter,
        live_provider: bool,
        artifact_dir: Path,
        stop_after_event: str | None,
    ) -> None:
        self.repository = repository
        self.signal = signal
        self.probe = probe
        self.live_provider = live_provider
        self.artifact_dir = artifact_dir
        self.stop_after_event = stop_after_event
        self.last_output: dict[str, Any] | None = None
        self.unavailable_reason: str | None = None
        self.unknown_outcome_reason: str | None = None

    @staticmethod
    def _identity(process: ResearchProcess) -> _InvocationIdentity:
        return _invocation_identity(
            root_process=process,
            process=process,
            kind="director",
            request_id="request_boot_director",
        )

    def _persisted_output(self, process: ResearchProcess) -> dict[str, Any] | None:
        try:
            decision = self.repository.get_decision("decision_boot_director_workflow")
        except DecisionNotFound:
            return None
        if decision.process_id != process.id:
            raise ValueError("director receipt process anchor mismatch")
        raw = decision.raw
        output = raw.get("model_output") if isinstance(raw, Mapping) else None
        if not isinstance(output, Mapping):
            raise ValueError("director receipt output is missing")
        plain = dict(output)
        if raw.get("output_sha256") != _sha256(plain):
            raise ValueError("director receipt output hash mismatch")
        if raw.get("request_id") != "request_boot_director":
            raise ValueError("director receipt request ID mismatch")
        outcome = self.probe.outcome(self._identity(process))
        if (
            outcome is None
            or _canonical_json(outcome.result) != _canonical_json(plain)
        ):
            raise ValueError("director invocation witness result mismatch")
        expected_witness = {
            "invocation_intent_sha256": outcome.intent_event_sha256,
            "invocation_occurrence_id": outcome.occurrence_id,
            "invocation_result_event_sha256": outcome.result_event_sha256,
        }
        if any(raw.get(name) != value for name, value in expected_witness.items()):
            raise ValueError("director invocation witness anchor mismatch")
        if self.live_provider:
            _validate_live_model_output(plain)
        self.last_output = plain
        return plain

    def _dispatch_output(self, dossier_snapshot: object) -> dict[str, Any]:
        if self.live_provider:
            return _validate_live_model_output(
                _invoke_live_model(
                    operation="director",
                    signal=self.signal,
                    artifact_dir=self.artifact_dir,
                    evidence_pack={
                        "signal_id": self.signal["signal_id"],
                        "title": self.signal["title"],
                        "questions": self.signal["questions"],
                        "snapshot": str(dossier_snapshot),
                    },
                )
            )
        return {
            "_simulation_only": True,
            "bounded_questions": list(self.signal["questions"]),
            "objective": str(self.signal["title"]),
            "workflow_summary": (
                "Analyze evidence, run a critic revision, execute a governed "
                "follow-up, evaluate retrieval recall, review artifacts, and "
                "propose one Stage A improvement."
            ),
        }

    def plan(
        self,
        process: ResearchProcess,
        dossier_snapshot: object,
        capability_inventory: object,
    ) -> ResearchContract:
        del capability_inventory
        request_id = "request_boot_director"
        identity = self._identity(process)
        output = self._persisted_output(process)
        if output is None:
            _inject_restart(self.stop_after_event, "director.before_dispatch")
            try:
                outcome = self.probe.dispatch(
                    identity,
                    lambda: self._dispatch_output(dossier_snapshot),
                    bind_intent=lambda binding: _persist_invocation_binding(
                        self.repository,
                        self.probe,
                        binding,
                    ),
                    after_invoke=lambda: _inject_restart(
                        self.stop_after_event,
                        "director.after_invoke_return_before_result_persist",
                    ),
                )
                output = outcome.result
                if self.live_provider:
                    output = _validate_live_model_output(output)
            except _AmbiguousInvocation as exc:
                self.unknown_outcome_reason = str(exc)
                self.last_output = {
                    "provider_status": "blocked_unknown_external_outcome"
                }
                output = self.last_output
            except _LiveProviderUnavailable as exc:
                self.unavailable_reason = str(exc)
                self.last_output = {"provider_status": "blocked_model_unavailable"}
                output = self.last_output
            else:
                self.last_output = output
                _inject_restart(self.stop_after_event, "director.after_dispatch")
                _inject_restart(
                    self.stop_after_event,
                    "director.before_receipt_persist",
                )
                _append_decision_once(
                    self.repository,
                    CognitiveDecision(
                        id="decision_boot_director_workflow",
                        process_id=process.id,
                        operation="director.workflow_planned",
                        decision_summary=(
                            "Planned a bounded Stage A Research OS workflow."
                        ),
                        evidence_ids=process.evidence_ids,
                        uncertainty=0.2,
                        proposed_syscalls=(),
                        child_workflow_requests=(),
                        expected_information_gain=0.9,
                        stop_or_continue="continue",
                        created_at=_FIXED_NOW,
                        raw={
                            "execution_kind": (
                                "live_provider"
                                if self.live_provider
                                else "deterministic_simulation"
                            ),
                            "invocation_intent_sha256": (
                                outcome.intent_event_sha256
                            ),
                            "invocation_occurrence_id": outcome.occurrence_id,
                            "invocation_result_event_sha256": (
                                outcome.result_event_sha256
                            ),
                            "model_output": output,
                            "output_sha256": _sha256(output),
                            "request_id": request_id,
                        },
                    ),
                )
                _inject_restart(
                    self.stop_after_event,
                    "director.after_receipt_persist",
                )
        objective = str(
            (self.last_output or {}).get("objective") or self.signal["title"]
        )
        return ResearchContract(
            contract_id="contract_research_microkernel_boot",
            dossier_id=process.dossier_id,
            objective=objective,
            task_type="research_os_boot",
            output_schema=("experiment", "artifact_review", "proposal"),
            allowed_tools=(),
            allowed_child_task_types=(
                "research.evidence_analysis",
                "research.critic",
                "research.followup",
                "research.experiment",
                "research.artifact_review",
                "system.improvement_proposal",
            ),
            required_evidence_ids=tuple(str(item) for item in self.signal["evidence_ids"]),
            max_depth=1,
            max_tasks=6,
        )


class _BootOrchestratorFactory:
    def __init__(
        self,
        *,
        repository: SQLMicrokernelRepository,
        scheduler: ResearchScheduler,
        lease_broker: LeaseBroker,
        blackboard: ResearchBlackboard,
        director: _BootDirector,
        signal: Mapping[str, Any],
        contract_config: Mapping[str, Any],
        probe: _ProbeCounter,
        live_provider: bool,
        artifact_dir: Path,
        stop_after_event: str | None,
    ) -> None:
        self.values = {
            "repository": repository,
            "scheduler": scheduler,
            "lease_broker": lease_broker,
            "blackboard": blackboard,
            "director": director,
            "signal": signal,
            "contract_config": contract_config,
            "probe": probe,
            "live_provider": live_provider,
            "artifact_dir": artifact_dir,
            "stop_after_event": stop_after_event,
        }

    def open(self, **kwargs: Any) -> _BootSession:
        return _BootSession(open_kwargs=kwargs, **self.values)


class _ProcessScopedRepository:
    """Delegate repository operations while exposing only one recovery process."""

    def __init__(
        self,
        repository: SQLMicrokernelRepository,
        process_id: str,
    ) -> None:
        self.repository = repository
        self.process_id = process_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self.repository, name)

    def list_active_recovery_processes(
        self,
        *,
        limit: int,
        states: Sequence[ProcessState],
    ) -> list[ResearchProcess]:
        candidates = self.repository.list_active_recovery_processes(
            limit=1000,
            states=states,
        )
        return [
            process
            for process in candidates
            if process.id == self.process_id
        ][:limit]


class _ChildDirector:
    def __init__(self, spec: _ChildSpec) -> None:
        self.spec = spec

    def plan(
        self,
        process: ResearchProcess,
        dossier_snapshot: object,
        capability_inventory: object,
    ) -> ResearchContract:
        del dossier_snapshot, capability_inventory
        if process.id != self.spec.process_id:
            raise ValueError("child director received the wrong process")
        return ResearchContract(
            contract_id=f"contract_boot_child_{self.spec.role}",
            dossier_id=process.dossier_id,
            objective=process.objective,
            task_type=process.process_type,
            output_schema=("worker_receipt",),
            allowed_tools=(),
            allowed_child_task_types=(),
            required_evidence_ids=process.evidence_ids,
            max_depth=0,
            max_tasks=1,
        )


def _stored_worker_receipt(
    repository: SQLMicrokernelRepository,
    process_id: str,
) -> dict[str, Any] | None:
    rows = [
        event
        for event in repository.list_events(process_id)
        if event.event_type == _WORKER_RECEIPT_EVENT
    ]
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("worker process has multiple durable receipts")
    payload = to_plain_json(rows[0].payload)
    if not isinstance(payload, dict):
        raise TypeError("worker receipt payload must be an object")
    output = payload.get("output")
    if not isinstance(output, dict):
        raise ValueError("worker receipt output is missing")
    if payload.get("output_sha256") != _sha256(output):
        raise ValueError("worker receipt output hash mismatch")
    return payload


class _ChildOrchestrationSession:
    requires_tools = False

    def __init__(
        self,
        *,
        open_kwargs: Mapping[str, Any],
        repository: SQLMicrokernelRepository,
        spec: _ChildSpec,
        probe: _ProbeCounter,
        produce: Callable[[str, ResearchProcess], Mapping[str, Any]],
        stop_after_event: str | None,
    ) -> None:
        self.open_kwargs = dict(open_kwargs)
        self.repository = repository
        self.spec = spec
        self.probe = probe
        self.produce = produce
        self.stop_after_event = stop_after_event

    def _validated_dispatch(self, value: Mapping[str, Any]) -> dict[str, Any]:
        payload = dict(value)
        if payload.get("status") not in {
            "blocked_model_unavailable",
            "blocked_unknown_external_outcome",
            "completed_validated",
        }:
            raise ValueError("worker dispatch returned an invalid status")
        for name in ("execution_kind", "output"):
            if name not in payload:
                raise ValueError(f"worker dispatch is missing {name}")
        if not isinstance(payload["execution_kind"], str):
            raise ValueError("worker execution kind is invalid")
        if not isinstance(payload["output"], dict):
            raise ValueError("worker output is invalid")
        evidence_ids = payload.get("evidence_ids", [])
        blockers = payload.get("blockers", [])
        if not isinstance(evidence_ids, list) or not isinstance(blockers, list):
            raise ValueError("worker dispatch metadata is invalid")
        try:
            director = self.repository.get_decision("decision_boot_director_workflow")
        except DecisionNotFound as exc:
            raise ValueError("worker dispatch has no director provenance") from exc
        director_raw = director.raw
        live_mode = director_raw.get("execution_kind") == "live_provider"
        execution_kind = payload["execution_kind"]
        if live_mode and _forbidden_live_output(payload["output"]):
            raise ValueError("live worker output has forbidden provenance")
        if payload["status"] == "completed_validated" and live_mode:
            if self.spec.role == "critic":
                model_output = payload["output"].get("model_output")
                validated = _validate_live_model_output(model_output)
                if (
                    execution_kind != "live_provider"
                    or payload.get("provider_provenance") != validated.get("_ai")
                ):
                    raise ValueError("live critic dispatch provenance mismatch")
            elif (
                execution_kind != "deterministic_algorithm"
                or "provider_provenance" in payload
            ):
                raise ValueError("deterministic worker masqueraded as live provider")
        elif (
            payload["status"] == "completed_validated"
            and execution_kind != "deterministic_simulation"
        ):
            raise ValueError("simulation worker dispatch provenance mismatch")
        return payload

    def _persisted_or_dispatched(self, process: ResearchProcess) -> dict[str, Any]:
        stored = _stored_worker_receipt(self.repository, process.id)
        if stored is not None:
            return stored
        request_id = str(process.raw["durable_request_id"])
        if process.parent_process_id is None:
            raise ValueError("worker process has no root process binding")
        root_process = self.repository.get_process(process.parent_process_id)
        identity = _invocation_identity(
            root_process=root_process,
            process=process,
            kind="worker",
            request_id=request_id,
        )
        prefix = f"worker.{self.spec.role}"
        _inject_restart(self.stop_after_event, f"{prefix}.before_dispatch")
        try:
            outcome = self.probe.dispatch(
                identity,
                lambda: self.produce(self.spec.role, process),
                bind_intent=lambda binding: _persist_invocation_binding(
                    self.repository,
                    self.probe,
                    binding,
                ),
                after_invoke=lambda: _inject_restart(
                    self.stop_after_event,
                    f"{prefix}.after_invoke_return_before_result_persist",
                ),
            )
        except _AmbiguousInvocation as exc:
            dispatched = {
                "blockers": ["invocation_reconciliation_required"],
                "evidence_ids": [],
                "execution_kind": "unknown_external_outcome",
                "output": {
                    "occurrence_id": exc.occurrence_id,
                    "request_id": exc.request_id,
                    "status": "blocked_unknown_external_outcome",
                },
                "status": "blocked_unknown_external_outcome",
            }
            occurrence_id = exc.occurrence_id
            intent_event_sha256 = exc.intent_event_sha256
            result_event_sha256 = None
        else:
            dispatched = self._validated_dispatch(outcome.result)
            occurrence_id = outcome.occurrence_id
            intent_event_sha256 = outcome.intent_event_sha256
            result_event_sha256 = outcome.result_event_sha256
            _inject_restart(self.stop_after_event, f"{prefix}.after_dispatch")
        _inject_restart(
            self.stop_after_event,
            f"{prefix}.before_receipt_persist",
        )
        output = dispatched["output"]
        receipt = {
            "attempt_id": self.open_kwargs["attempt_id"],
            "blackboard_anchor": self.open_kwargs["blackboard_anchor"],
            "blackboard_sequence": self.open_kwargs["blackboard_sequence"],
            "blockers": list(dispatched.get("blockers", [])),
            "checkpoint_sha256": self.open_kwargs["checkpoint_sha256"],
            "context_receipt_sha256": self.open_kwargs[
                "context_receipt_sha256"
            ],
            "evidence_ids": list(dispatched.get("evidence_ids", [])),
            "execution_kind": dispatched["execution_kind"],
            "invocation_intent_sha256": intent_event_sha256,
            "invocation_occurrence_id": occurrence_id,
            "output": output,
            "output_sha256": _sha256(output),
            "request_id": request_id,
            "role": self.spec.role,
            "run_id": self.open_kwargs["run_id"],
            "status": dispatched["status"],
        }
        if result_event_sha256 is not None:
            receipt["invocation_result_event_sha256"] = result_event_sha256
        provenance = dispatched.get("provider_provenance")
        if isinstance(provenance, Mapping):
            receipt["provider_provenance"] = dict(provenance)
        _append_event_once(
            self.repository,
            process.id,
            _WORKER_RECEIPT_EVENT,
            receipt,
        )
        _inject_restart(
            self.stop_after_event,
            f"{prefix}.after_receipt_persist",
        )
        if self.spec.role == "followup_research":
            current = self.repository.get_process(process.id)
            if current.version != process.version:
                raise _ChildReceiptHandoff(process.id)
        return receipt

    def _receipt(
        self,
        process: ResearchProcess,
        worker_receipt: Mapping[str, Any],
    ) -> OrchestrationExecutionReceipt:
        status = str(worker_receipt["status"])
        blockers = tuple(str(item) for item in worker_receipt.get("blockers", ()))
        task = TaskNode(
            task_id=f"task_boot_{self.spec.role}",
            dossier_id=process.dossier_id,
            objective=process.objective,
            task_type=process.process_type,
            evidence_ids=process.evidence_ids,
        )
        result = OrchestrationResult(
            status=status,
            task_graph=TaskGraph(
                f"graph_boot_{self.spec.role}",
                process.dossier_id,
                (task,),
            ),
            worker_outputs=(),
            context_envelopes=(),
            evaluation_decisions=(EvaluationDecision(status, blockers),),
            cumulative_model_cost_usd=0.0,
            blackboard_sequence=int(self.open_kwargs["blackboard_sequence"]),
        )
        result_refs = (
            (
                f"worker-receipt:{worker_receipt['request_id']}:"
                f"{worker_receipt['output_sha256']}"
            ),
        ) if status == "completed_validated" else ()
        return OrchestrationExecutionReceipt(
            run_id=str(self.open_kwargs["run_id"]),
            process_id=process.id,
            attempt_id=str(self.open_kwargs["attempt_id"]),
            contract_id=self.open_kwargs["contract"].contract_id,
            contract_anchor=str(self.open_kwargs["contract_anchor"]),
            blackboard_anchor=str(self.open_kwargs["blackboard_anchor"]),
            context_receipt_sha256=str(
                self.open_kwargs["context_receipt_sha256"]
            ),
            checkpoint_sha256=str(self.open_kwargs["checkpoint_sha256"]),
            provider_receipt_ids=(),
            gateway_receipt_ids=(),
            trusted_model_cost_usd=0.0,
            measured_wall_seconds=1,
            status=status,
            result_refs=result_refs,
            blockers=blockers,
            orchestration_result=result,
        )

    def execute(self) -> OrchestrationExecutionReceipt:
        process = self.open_kwargs["process"]
        worker_receipt = self._persisted_or_dispatched(process)
        return self._receipt(process, worker_receipt)


class _ChildOrchestratorFactory:
    def __init__(
        self,
        *,
        repository: SQLMicrokernelRepository,
        spec: _ChildSpec,
        probe: _ProbeCounter,
        produce: Callable[[str, ResearchProcess], Mapping[str, Any]],
        stop_after_event: str | None,
    ) -> None:
        self.repository = repository
        self.spec = spec
        self.probe = probe
        self.produce = produce
        self.stop_after_event = stop_after_event

    def open(self, **kwargs: Any) -> _ChildOrchestrationSession:
        return _ChildOrchestrationSession(
            open_kwargs=kwargs,
            repository=self.repository,
            spec=self.spec,
            probe=self.probe,
            produce=self.produce,
            stop_after_event=self.stop_after_event,
        )


class _BootSession:
    requires_tools = False

    def __init__(
        self,
        *,
        open_kwargs: Mapping[str, Any],
        repository: SQLMicrokernelRepository,
        scheduler: ResearchScheduler,
        lease_broker: LeaseBroker,
        blackboard: ResearchBlackboard,
        director: _BootDirector,
        signal: Mapping[str, Any],
        contract_config: Mapping[str, Any],
        probe: _ProbeCounter,
        live_provider: bool,
        artifact_dir: Path,
        stop_after_event: str | None,
    ) -> None:
        self.open_kwargs = dict(open_kwargs)
        self.repository = repository
        self.scheduler = scheduler
        self.lease_broker = lease_broker
        self.blackboard = blackboard
        self.director = director
        self.signal = signal
        self.contract_config = contract_config
        self.probe = probe
        self.live_provider = live_provider
        self.artifact_dir = artifact_dir
        self.stop_after_event = stop_after_event
        self.root = self.open_kwargs["process"]
        self.specs = _child_specs(contract_config)
        self.spec_by_role = {spec.role: spec for spec in self.specs}

    def _receipt(
        self,
        status: str,
        *,
        blockers: tuple[str, ...] = (),
    ) -> OrchestrationExecutionReceipt:
        task = TaskNode(
            task_id="task_research_microkernel_boot",
            dossier_id=self.root.dossier_id,
            objective=self.open_kwargs["contract"].objective,
            task_type="research_os_boot",
            evidence_ids=self.root.evidence_ids,
        )
        result = OrchestrationResult(
            status=status,
            task_graph=TaskGraph(
                "graph_research_microkernel_boot",
                self.root.dossier_id,
                (task,),
            ),
            worker_outputs=(),
            context_envelopes=(),
            evaluation_decisions=(EvaluationDecision(status, blockers),),
            cumulative_model_cost_usd=0.0,
            blackboard_sequence=int(self.open_kwargs["blackboard_sequence"]),
        )
        return OrchestrationExecutionReceipt(
            run_id=str(self.open_kwargs["run_id"]),
            process_id=self.root.id,
            attempt_id=str(self.open_kwargs["attempt_id"]),
            contract_id=self.open_kwargs["contract"].contract_id,
            contract_anchor=str(self.open_kwargs["contract_anchor"]),
            blackboard_anchor=str(self.open_kwargs["blackboard_anchor"]),
            context_receipt_sha256=str(
                self.open_kwargs["context_receipt_sha256"]
            ),
            checkpoint_sha256=str(self.open_kwargs["checkpoint_sha256"]),
            provider_receipt_ids=(),
            gateway_receipt_ids=(),
            trusted_model_cost_usd=0.0,
            measured_wall_seconds=1,
            status=status,
            result_refs=(
                (
                    "experiment:experiment_boot_retrieval",
                    "proposal:proposal_boot_retrieval",
                )
                if status == "completed_validated"
                else ()
            ),
            blockers=blockers,
            orchestration_result=result,
        )

    def _ensure_prelude(self) -> None:
        current = self.repository.get_process(self.root.id)
        if current.state is not ProcessState.RUNNING:
            raise ValueError("boot root process must be running")
        if current.autonomy_lease_id is None:
            raise ValueError("boot root process has no lease")
        lease = self.repository.get_lease(current.autonomy_lease_id)
        _append_event_once(
            self.repository,
            current.id,
            "lease.issued",
            {
                "allowed_capabilities": list(lease.allowed_capabilities),
                "lease_id": lease.id,
            },
        )
        _append_event_once(
            self.repository,
            current.id,
            "process.running",
            {
                "attempt_id": current.checkpoint["attempt_id"],
                "run_id": current.checkpoint["orchestration_run_id"],
            },
        )
        _append_event_once(
            self.repository,
            current.id,
            "context.allocated",
            {
                "context_receipt_sha256": current.checkpoint[
                    "context_receipt_sha256"
                ],
                "context_snapshot_id": current.context_snapshot_id,
            },
        )
        try:
            director_decision = self.repository.get_decision(
                "decision_boot_director_workflow"
            )
        except DecisionNotFound as exc:
            raise ValueError("durable director receipt is missing") from exc
        _append_event_once(
            self.repository,
            current.id,
            "director.workflow_planned",
            {
                "contract_id": self.open_kwargs["contract"].contract_id,
                "decision_id": director_decision.id,
                "request_id": director_decision.raw["request_id"],
                "output_sha256": director_decision.raw["output_sha256"],
            },
        )

    def _ensure_children(self) -> bool:
        current_root = self.repository.get_process(self.root.id)
        if current_root.autonomy_lease_id is None:
            raise ValueError("boot root process has no lease")
        parent_lease = self.repository.get_lease(current_root.autonomy_lease_id)
        process_id_by_role = {spec.role: spec.process_id for spec in self.specs}
        evidence_by_role = {
            "evidence_analyst": (
                "evidence_boot_baseline",
                "evidence_boot_primary",
            ),
            "critic": ("evidence_boot_primary",),
            "followup_research": ("evidence_boot_mechanism",),
            "experiment": (
                "evidence_boot_baseline",
                "evidence_boot_mechanism",
                "evidence_boot_primary",
            ),
            "artifact_review": (
                "evidence_boot_baseline",
                "evidence_boot_mechanism",
                "evidence_boot_primary",
            ),
            "system_improvement": (
                "evidence_boot_baseline",
                "evidence_boot_mechanism",
                "evidence_boot_primary",
            ),
        }
        for spec in self.specs:
            try:
                self.repository.get_process(spec.process_id)
                continue
            except ProcessNotFound:
                pass
            child_lease = self.lease_broker.derive_child_lease(
                parent_lease,
                principal=f"worker:{spec.role}",
                purpose=spec.objective,
                capabilities=(Capability.CONTEXT_REQUEST,),
                dossier_ids=(current_root.dossier_id,),
                allowed_paths=(),
                allowed_services=(),
                allowed_network_scopes=(),
                privacy_scopes=("public",),
                max_model_cost_usd=2.0,
                max_compute_cost_usd=0.5,
                max_wall_seconds=300,
                expires_at=parent_lease.expires_at,
            )
            self.repository.create_process(
                ResearchProcess.create(
                    process_id=spec.process_id,
                    dossier_id=current_root.dossier_id,
                    process_type=spec.process_type,
                    objective=spec.objective,
                    priority=current_root.priority,
                    budget=ProcessBudget(
                        max_model_cost_usd=2.0,
                        max_compute_cost_usd=0.5,
                        max_wall_seconds=300,
                    ),
                    state=ProcessState.QUEUED,
                    parent_process_id=current_root.id,
                    autonomy_lease_id=child_lease.id,
                    context_snapshot_id=None,
                    evidence_ids=evidence_by_role[spec.role],
                    dependencies=tuple(
                        process_id_by_role[role]
                        for role in spec.dependency_roles
                    ),
                    checkpoint={
                        "boot_role": spec.role,
                        "budget_usage": {
                            "compute_cost_usd": 0.0,
                            "model_cost_usd": 0.0,
                            "wall_seconds": 0,
                        },
                        "request_id": f"request_boot_{spec.role}",
                    },
                    created_at=_FIXED_NOW,
                    updated_at=_FIXED_NOW,
                    raw={
                        "boot_role": spec.role,
                        "durable_request_id": f"request_boot_{spec.role}",
                    },
                )
            )
        return _append_event_once(
            self.repository,
            current_root.id,
            "child.requested",
            {
                "child_process_ids": [spec.process_id for spec in self.specs],
                "request_count": len(self.specs),
            },
        )

    @staticmethod
    def _running_checkpoint_sha256(checkpoint: Mapping[str, Any]) -> str:
        return _sha256(
            {
                key: value
                for key, value in checkpoint.items()
                if key
                not in {
                    "checkpoint_sha256",
                    "runtime_claim_expires_at",
                    "runtime_claim_id",
                }
            }
        )

    def _reanchor_running_child(self, role: str) -> ResearchProcess:
        process = self.repository.get_process(self.spec_by_role[role].process_id)
        if process.state is not ProcessState.RUNNING:
            return process
        checkpoint = to_plain_json(process.checkpoint)
        if not isinstance(checkpoint, dict):
            raise TypeError("child checkpoint must be an object")
        expected = self._running_checkpoint_sha256(checkpoint)
        if checkpoint.get("checkpoint_sha256") == expected:
            return process
        checkpoint["checkpoint_sha256"] = expected
        return self.repository.update_process(
            replace(process, checkpoint=checkpoint, updated_at=_FIXED_NOW),
            expected_version=process.version,
            event_type="boot.recovery_checkpoint_reanchored",
            actor_id=_BOOT_ACTOR_ID,
            event_payload={"process_id": process.id, "role": role},
        )

    def _run_child_runtime(self, role: str) -> ResearchProcess:
        spec = self.spec_by_role[role]
        process = self.repository.get_process(spec.process_id)
        if process.state in _CHILD_TERMINAL_STATES:
            if process.state is not ProcessState.COMPLETED_VALIDATED:
                raise _ChildExecutionFailed(process.state.value, process.blockers)
            return process
        if (
            process.state is ProcessState.RUNNING
            and self.probe.has_occurrence("worker", f"request_boot_{role}")
        ):
            process = self._reanchor_running_child(role)
        scoped_repository = _ProcessScopedRepository(self.repository, process.id)
        runtime = MicrokernelRuntime(
            repository=scoped_repository,
            scheduler=self.scheduler,
            lease_broker=self.lease_broker,
            director=_ChildDirector(spec),
            orchestrator_factory=_ChildOrchestratorFactory(
                repository=self.repository,
                spec=spec,
                probe=self.probe,
                produce=self._produce_worker,
                stop_after_event=self.stop_after_event,
            ),
            blackboard=self.blackboard,
            now=lambda: _FIXED_NOW,
            runtime_id=f"runtime_research_os_boot_{role}",
        )
        try:
            runtime.tick(limit=1)
        except _ChildReceiptHandoff:
            self._reanchor_running_child(role)
            runtime.tick(limit=1)
        stored = self.repository.get_process(process.id)
        if stored.state is not ProcessState.COMPLETED_VALIDATED:
            if stored.state in _CHILD_TERMINAL_STATES:
                raise _ChildExecutionFailed(stored.state.value, stored.blockers)
            raise ValueError(f"child runtime did not settle process {stored.id}")
        receipt = stored.checkpoint.get("orchestration_receipt")
        if not isinstance(receipt, Mapping):
            raise ValueError(f"child runtime receipt is missing: {role}")
        expected_anchors = {
            "attempt_id": stored.checkpoint.get("attempt_id"),
            "blackboard_anchor": stored.checkpoint.get("blackboard_anchor"),
            "context_receipt_sha256": stored.checkpoint.get(
                "context_receipt_sha256"
            ),
            "process_id": stored.id,
            "run_id": stored.checkpoint.get("orchestration_run_id"),
        }
        if any(receipt.get(name) != value for name, value in expected_anchors.items()):
            raise ValueError(f"child runtime receipt anchor mismatch: {role}")
        return stored

    def _worker_output(self, role: str) -> dict[str, Any]:
        receipt = _stored_worker_receipt(
            self.repository,
            self.spec_by_role[role].process_id,
        )
        if receipt is None:
            raise ValueError(f"worker receipt is missing: {role}")
        output = receipt.get("output")
        if not isinstance(output, dict):
            raise ValueError(f"worker output is missing: {role}")
        return output

    def _dispatch_result(
        self,
        *,
        role: str,
        output: Mapping[str, Any],
        evidence_ids: Sequence[str] = (),
        execution_kind: str | None = None,
        provider_provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "blockers": [],
            "evidence_ids": list(evidence_ids),
            "execution_kind": execution_kind or (
                "deterministic_algorithm"
                if self.live_provider
                else "deterministic_simulation"
            ),
            "output": dict(output),
            "status": "completed_validated",
        }
        if provider_provenance is not None:
            result["provider_provenance"] = dict(provider_provenance)
        return result

    def _produce_evidence_analyst(self) -> dict[str, Any]:
        analysis: dict[str, Any] = {
            "analysis_method": "preserved_baseline_comparison",
            "evidence_ids": [
                "evidence_boot_primary",
                "evidence_boot_baseline",
            ],
            "finding": "The reported gain must remain anchored to the baseline.",
        }
        if not self.live_provider:
            analysis["_simulation_only"] = True
        return self._dispatch_result(
            role="evidence_analyst",
            output={"analysis": analysis},
            evidence_ids=("evidence_boot_baseline", "evidence_boot_primary"),
        )

    def _run_evidence_analyst(self) -> ResearchProcess:
        return self._run_child_runtime("evidence_analyst")

    def _critic_output(self, analyst: ResearchProcess) -> dict[str, Any]:
        if self.live_provider:
            output = _invoke_live_model(
                operation="critic",
                signal=self.signal,
                artifact_dir=self.artifact_dir,
                evidence_pack={
                    "analyst_result_refs": list(analyst.result_refs),
                    "available_evidence_ids": sorted(
                        set(self.root.evidence_ids) | set(analyst.evidence_ids)
                    ),
                    "questions": self.signal["questions"],
                },
            )
            return _validate_live_model_output(output)
        return {
            "_simulation_only": True,
            "bounded_follow_up_question": "Which mechanism could explain the measured gain?",
            "gap_summary": "The baseline comparison does not yet identify a mechanism.",
            "requested_evidence_id": "evidence_boot_mechanism",
        }

    @staticmethod
    def _validated_critic_gap(output: Mapping[str, Any]) -> tuple[str, str]:
        question = output.get("bounded_follow_up_question")
        evidence_id = output.get("requested_evidence_id")
        if (
            not isinstance(question, str)
            or not question.strip().endswith("?")
            or len(question) > 180
            or question.count("?") != 1
        ):
            raise ValueError("critic follow-up question is not bounded")
        if evidence_id != "evidence_boot_mechanism":
            raise ValueError("critic requested evidence outside the locked fixture")
        return question, str(evidence_id)

    def _produce_critic(self) -> dict[str, Any]:
        analyst = self.repository.get_process(
            self.spec_by_role["evidence_analyst"].process_id
        )
        output = self._critic_output(analyst)
        self._validated_critic_gap(output)
        provenance = output.get("_ai") if self.live_provider else None
        return self._dispatch_result(
            role="critic",
            output={"model_output": output},
            evidence_ids=("evidence_boot_primary",),
            execution_kind=(
                "live_provider"
                if self.live_provider
                else "deterministic_simulation"
            ),
            provider_provenance=(
                provenance if isinstance(provenance, Mapping) else None
            ),
        )

    def _run_critic(self, analyst: ResearchProcess) -> tuple[ResearchProcess, str, str]:
        del analyst
        critic = self._run_child_runtime("critic")
        worker_output = self._worker_output("critic")
        stored_output = worker_output.get("model_output")
        if not isinstance(stored_output, Mapping):
            raise ValueError("critic output was not persisted")
        question, evidence_id = self._validated_critic_gap(stored_output)
        return critic, question, evidence_id

    def _record_critic_gap(self, question: str, evidence_id: str) -> None:
        _append_decision_once(
            self.repository,
            CognitiveDecision(
                id="decision_boot_critic_gap",
                process_id=self.root.id,
                operation="critic.research_gap_found",
                decision_summary="The critic found one bounded mechanism gap.",
                evidence_ids=self.root.evidence_ids,
                uncertainty=0.35,
                proposed_syscalls=(
                    {
                        "operation": "context.inspect",
                        "request_id": "syscall_boot_followup_1",
                        "requested_evidence_id": evidence_id,
                    },
                ),
                child_workflow_requests=(),
                expected_information_gain=0.75,
                stop_or_continue="continue",
                created_at=_FIXED_NOW,
                raw={"bounded_follow_up_question": question},
            ),
        )
        _append_event_once(
            self.repository,
            self.root.id,
            "critic.research_gap_found",
            {
                "bounded_follow_up_question": question,
                "decision_id": "decision_boot_critic_gap",
                "requested_evidence_id": evidence_id,
            },
        )

    def _produce_followup(self, running: ResearchProcess) -> dict[str, Any]:
        critic_output = self._worker_output("critic").get("model_output")
        if not isinstance(critic_output, Mapping):
            raise ValueError("critic output was not persisted")
        question, evidence_id = self._validated_critic_gap(critic_output)
        if running.autonomy_lease_id is None:
            raise ValueError("follow-up child has no lease")
        broker = SyscallBroker(
            self.repository,
            lease_broker=self.lease_broker,
            now=lambda: _FIXED_NOW,
            monotonic=lambda: 0.0,
        )

        def inspect_context(
            arguments: Mapping[str, Any],
            _execution_context: object,
        ) -> SyscallResult:
            if arguments.get("requested_evidence_id") != evidence_id:
                raise ValueError("governed context request changed evidence identity")
            return SyscallResult(
                output={
                    "evidence_ids": [evidence_id],
                    "summary": "Bounded mechanism evidence located in the fixture corpus.",
                }
            )

        broker.register(
            SyscallHandler(
                operation="context.inspect",
                required_capability=Capability.CONTEXT_REQUEST,
                argument_schema=UntargetedArgumentsSchema(
                    allowed_fields=("question", "requested_evidence_id")
                ),
                invoke=inspect_context,
            )
        )
        receipt = broker.execute(
            SyscallRequest(
                request_id="syscall_boot_followup_1",
                process_id=running.id,
                lease_id=running.autonomy_lease_id,
                dossier_id=running.dossier_id,
                context_receipt_sha256=str(
                    running.checkpoint["context_receipt_sha256"]
                ),
                capability=Capability.CONTEXT_REQUEST,
                operation="context.inspect",
                arguments={
                    "question": question,
                    "requested_evidence_id": evidence_id,
                },
                estimated_usage=ResourceUsage(wall_seconds=1),
            )
        )
        if receipt.status != "completed" or evidence_id not in receipt.output.get(
            "evidence_ids", ()
        ):
            raise ValueError("governed follow-up did not add the requested evidence")
        mechanism = _observation(self.signal, evidence_id)
        current_observations = self.blackboard.snapshot(running.dossier_id).observations
        if all(
            item.observation_id != mechanism.observation_id
            for item in current_observations
        ):
            self.blackboard.append_observation(mechanism)
        observation_payload = {
            "chunk_id": mechanism.chunk_id,
            "dossier_id": mechanism.dossier_id,
            "evidence_ids": list(mechanism.evidence_ids),
            "observation_id": mechanism.observation_id,
            "observation_type": mechanism.observation_type,
            "source_ref": mechanism.source_ref,
            "text": mechanism.text,
        }
        return self._dispatch_result(
            role="followup_research",
            output={
                "evidence_observation": {
                    **observation_payload,
                    "observation_sha256": _sha256(observation_payload),
                },
                "syscall_receipt": receipt.to_payload(),
            },
            evidence_ids=(evidence_id,),
        )

    def _run_followup(self, question: str, evidence_id: str) -> ResearchProcess:
        del question, evidence_id
        followup = self._run_child_runtime("followup_research")
        output = self._worker_output("followup_research")
        syscall_receipt = output.get("syscall_receipt")
        if not isinstance(syscall_receipt, Mapping):
            raise ValueError("follow-up syscall receipt was not persisted")
        _append_event_once(
            self.repository,
            self.root.id,
            "research.researched_again",
            {
                "evidence_ids": list(followup.evidence_ids),
                "syscall_request_id": syscall_receipt["request_id"],
            },
        )
        return followup

    def _record_hypothesis(self) -> None:
        _append_decision_once(
            self.repository,
            CognitiveDecision(
                id="decision_boot_hypothesis",
                process_id=self.root.id,
                operation="hypothesis.proposed",
                decision_summary=(
                    "Question expansion improves recall by retrieving mechanism evidence."
                ),
                evidence_ids=(
                    "evidence_boot_primary",
                    "evidence_boot_baseline",
                    "evidence_boot_mechanism",
                ),
                uncertainty=0.25,
                proposed_syscalls=(),
                child_workflow_requests=(),
                expected_information_gain=0.8,
                stop_or_continue="continue",
                created_at=_FIXED_NOW,
                raw={
                    "falsifier": "candidate recall is not greater than baseline recall",
                    "hypothesis_id": "hypothesis_boot_retrieval_gain",
                },
            ),
        )
        _append_event_once(
            self.repository,
            self.root.id,
            "hypothesis.proposed",
            {
                "decision_id": "decision_boot_hypothesis",
                "hypothesis_id": "hypothesis_boot_retrieval_gain",
            },
        )

    @staticmethod
    def _tokens(value: str) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", value.lower()))

    def _experiment_record(self) -> dict[str, Any]:
        experiment = self.signal["experiment"]
        if not isinstance(experiment, Mapping):
            raise ValueError("experiment fixture is invalid")
        persisted = self.blackboard.snapshot(str(self.signal["dossier_id"]))
        observations = [
            {
                "chunk_id": observation.chunk_id,
                "evidence_id": observation.evidence_ids[0],
                "observation_id": observation.observation_id,
                "source_ref": observation.source_ref,
                "text": observation.text,
            }
            for observation in persisted.observations
        ]
        relevant_ids = {str(item) for item in experiment["relevant_evidence_ids"]}
        claim_tokens = self._tokens(str(self.signal["title"]))
        query_tokens = self._tokens(str(experiment["query"]))
        baseline_ids = sorted(
            row["evidence_id"]
            for row in observations
            if claim_tokens <= self._tokens(row["text"])
        )
        candidate_ids = sorted(
            row["evidence_id"]
            for row in observations
            if len(query_tokens & self._tokens(row["text"])) >= 2
        )

        def result(policy_id: str, retrieved_ids: list[str]) -> dict[str, Any]:
            hit_count = len(set(retrieved_ids) & relevant_ids)
            return {
                "policy_id": policy_id,
                "recall": round(hit_count / len(relevant_ids), 6),
                "relevant_hit_count": hit_count,
                "retrieved_evidence_ids": retrieved_ids,
            }

        baseline = result(str(experiment["baseline_id"]), baseline_ids)
        candidate = result(str(experiment["candidate_id"]), candidate_ids)
        delta = round(float(candidate["recall"]) - float(baseline["recall"]), 6)
        decision = "keep" if delta > 0 else "revise"
        inputs = {
            "baseline_id": str(experiment["baseline_id"]),
            "candidate_id": str(experiment["candidate_id"]),
            "query": str(experiment["query"]),
            "raw_observations": observations,
            "raw_observations_sha256": _sha256(observations),
            "relevant_evidence_ids": sorted(relevant_ids),
        }
        return {
            "decision": decision,
            "experiment_id": "experiment_boot_retrieval",
            "inputs": inputs,
            "metric": {
                "candidate_recall": candidate["recall"],
                "delta": delta,
                "name": "recall",
                "baseline_recall": baseline["recall"],
            },
            "results": {"baseline": baseline, "candidate": candidate},
        }

    def _produce_experiment(self) -> dict[str, Any]:
        return self._dispatch_result(
            role="experiment",
            output={"experiment": self._experiment_record()},
        )

    def _run_experiment(self) -> ResearchProcess:
        process = self._run_child_runtime("experiment")
        record = self._worker_output("experiment").get("experiment")
        if not isinstance(record, Mapping):
            raise ValueError("experiment state was not persisted")
        _append_event_once(
            self.repository,
            self.root.id,
            "experiment.executed",
            {
                "experiment_id": record["experiment_id"],
                "raw_observations_sha256": record["inputs"][
                    "raw_observations_sha256"
                ],
            },
        )
        _append_event_once(
            self.repository,
            self.root.id,
            "experiment.metric_evaluated",
            {
                "decision": record["decision"],
                "metric": record["metric"],
            },
        )
        return process

    def _produce_artifact_review(self) -> dict[str, Any]:
        review = _review_snapshot(
            build_kernel_snapshot(
                self.repository,
                blackboard=self.blackboard,
                dossier_id=str(self.signal["dossier_id"]),
            ),
            require_proposal=False,
            signal=self.signal,
        )
        return self._dispatch_result(
            role="artifact_review",
            output={"artifact_review": review},
        )

    def _run_artifact_review(self) -> ResearchProcess:
        process = self._run_child_runtime("artifact_review")
        review = self._worker_output("artifact_review").get("artifact_review")
        if not isinstance(review, Mapping) or review.get("status") != "passed":
            raise BootArtifactReviewError("persisted artifact review did not pass")
        _append_event_once(
            self.repository,
            self.root.id,
            "artifact.reviewed",
            {
                "review_process_id": process.id,
                "status": review["status"],
            },
        )
        return process

    def _produce_system_improvement(self) -> dict[str, Any]:
        proposal = {
            "patch_ref": None,
            "promotion_allowed": False,
            "proposal_id": "proposal_boot_retrieval",
            "stage": "stage_a",
            "state": "proposed",
            "summary": (
                "Add question-expansion retrieval behind a reviewed experiment gate."
            ),
        }
        return self._dispatch_result(
            role="system_improvement",
            output={"proposal": proposal},
        )

    def _run_system_improvement(self) -> ResearchProcess:
        process = self._run_child_runtime("system_improvement")
        proposal = self._worker_output("system_improvement").get("proposal")
        if not isinstance(proposal, Mapping):
            raise ValueError("system improvement proposal was not persisted")
        _append_decision_once(
            self.repository,
            CognitiveDecision(
                id="decision_boot_system_improvement",
                process_id=self.root.id,
                operation="system_improvement.proposed",
                decision_summary=str(proposal["summary"]),
                evidence_ids=(
                    "evidence_boot_primary",
                    "evidence_boot_baseline",
                    "evidence_boot_mechanism",
                ),
                uncertainty=0.2,
                proposed_syscalls=(),
                child_workflow_requests=(),
                expected_information_gain=0.65,
                stop_or_continue="stop",
                created_at=_FIXED_NOW,
                raw={"proposal": dict(proposal)},
            ),
        )
        _append_event_once(
            self.repository,
            self.root.id,
            "system_improvement.proposed",
            {
                "promotion_allowed": proposal["promotion_allowed"],
                "proposal_id": proposal["proposal_id"],
                "state": proposal["state"],
            },
        )
        return process

    def _produce_worker(
        self,
        role: str,
        process: ResearchProcess,
    ) -> Mapping[str, Any]:
        try:
            if role == "evidence_analyst":
                return self._produce_evidence_analyst()
            if role == "critic":
                return self._produce_critic()
            if role == "followup_research":
                return self._produce_followup(process)
            if role == "experiment":
                return self._produce_experiment()
            if role == "artifact_review":
                return self._produce_artifact_review()
            if role == "system_improvement":
                return self._produce_system_improvement()
        except _LiveProviderUnavailable:
            return {
                "blockers": ["blocked_model_unavailable"],
                "evidence_ids": [],
                "execution_kind": "live_provider",
                "output": {"provider_status": "blocked_model_unavailable"},
                "status": "blocked_model_unavailable",
            }
        raise ValueError(f"unknown boot worker role: {role}")

    def execute(self) -> OrchestrationExecutionReceipt:
        if self.director.unknown_outcome_reason is not None:
            return self._receipt(
                "blocked_unknown_external_outcome",
                blockers=("invocation_reconciliation_required",),
            )
        if self.director.unavailable_reason is not None:
            return self._receipt(
                "blocked_model_unavailable",
                blockers=("blocked_model_unavailable",),
            )
        self._ensure_prelude()
        requested_now = self._ensure_children()
        if self.stop_after_event == "child.requested" and requested_now:
            raise _InjectedRestart("child.requested")
        try:
            analyst = self._run_evidence_analyst()
            critic, question, evidence_id = self._run_critic(analyst)
        except _ChildExecutionFailed as exc:
            return self._receipt(
                exc.status,
                blockers=exc.blockers or (exc.status,),
            )
        receipt_anchors: dict[str, str] = {}
        for child in (analyst, critic):
            receipt = child.checkpoint.get("orchestration_receipt")
            if not isinstance(receipt, Mapping):
                raise ValueError("validated child is missing its runtime receipt")
            receipt_anchors[child.id] = str(receipt["receipt_sha256"])
        _append_event_once(
            self.repository,
            self.root.id,
            "child.completed_validated",
            {
                "child_process_ids": [analyst.id, critic.id],
                "receipt_sha256_by_process": receipt_anchors,
            },
        )
        try:
            self._record_critic_gap(question, evidence_id)
            self._run_followup(question, evidence_id)
            self._record_hypothesis()
            self._run_experiment()
            self._run_artifact_review()
            self._run_system_improvement()
        except _ChildExecutionFailed as exc:
            return self._receipt(
                exc.status,
                blockers=exc.blockers or (exc.status,),
            )
        return self._receipt("completed_validated")


def _syscall_counts(snapshot: Mapping[str, object]) -> tuple[int, int]:
    processes = snapshot.get("processes")
    events = snapshot.get("events")
    if not isinstance(processes, list) or not isinstance(events, list):
        return 0, 0
    open_reservations = 0
    request_ids: list[str] = []
    for process in processes:
        if not isinstance(process, dict):
            continue
        checkpoint = process.get("checkpoint")
        if not isinstance(checkpoint, dict):
            continue
        syscall = checkpoint.get("syscall_v1")
        if not isinstance(syscall, dict):
            continue
        reservation = syscall.get("reservation")
        if not isinstance(reservation, dict):
            continue
        request_id = reservation.get("request_id")
        if isinstance(request_id, str):
            request_ids.append(request_id)
        if reservation.get("outcome_status") not in _TERMINAL_SYSCALL_OUTCOMES:
            open_reservations += 1
    completions = [
        event
        for event in events
        if isinstance(event, dict) and event.get("event_type") == "syscall.completed"
    ]
    completed_ids = [
        str(event.get("payload", {}).get("request_id"))
        for event in completions
        if isinstance(event.get("payload"), dict)
    ]
    duplicate_count = max(0, len(completed_ids) - len(set(completed_ids)))
    duplicate_count += max(0, len(request_ids) - len(set(request_ids)))
    return open_reservations, duplicate_count


def _review_snapshot(
    snapshot: Mapping[str, object],
    *,
    require_proposal: bool,
    signal: Mapping[str, Any],
) -> dict[str, Any]:
    processes = snapshot.get("processes")
    experiments = snapshot.get("experiments")
    decisions = snapshot.get("cognitive_decisions")
    blackboard = snapshot.get("blackboard")
    repository_events = snapshot.get("events")
    invocation_witness = snapshot.get("invocation_witness")
    worker_receipts = snapshot.get("worker_receipts")
    if (
        not isinstance(processes, list)
        or not isinstance(experiments, list)
        or not isinstance(blackboard, dict)
        or not isinstance(worker_receipts, list)
    ):
        raise BootArtifactReviewError("persisted process or experiment state is missing")
    witness_occurrence_by_request: dict[tuple[str, str], dict[str, Any]] = {}
    witness_result_by_occurrence: dict[str, dict[str, Any]] = {}
    if require_proposal:
        if not isinstance(invocation_witness, dict):
            raise BootArtifactReviewError("completed invocation witness is missing")
        try:
            witness_events = _validated_invocation_events(
                invocation_witness.get("events")
            )
        except _InvocationWitnessError as exc:
            raise BootArtifactReviewError(
                "completed invocation witness is invalid"
            ) from exc
        expected_witness = _invocation_witness_projection(witness_events)
        if _canonical_json(invocation_witness) != _canonical_json(expected_witness):
            raise BootArtifactReviewError("invocation witness digest mismatch")
        occurrences = expected_witness["occurrences"]
        expected_requests = {
            ("director", "request_boot_director"),
            *(
                ("worker", f"request_boot_{role}")
                for role in (
                    "artifact_review",
                    "critic",
                    "evidence_analyst",
                    "experiment",
                    "followup_research",
                    "system_improvement",
                )
            ),
        }
        actual_requests = [
            (str(occurrence["kind"]), str(occurrence["request_id"]))
            for occurrence in occurrences
        ]
        if (
            len(actual_requests) != len(expected_requests)
            or set(actual_requests) != expected_requests
            or any(
                occurrence.get("state") != "result_persisted"
                for occurrence in occurrences
            )
        ):
            raise BootArtifactReviewError(
                "invocation witness occurrence cardinality mismatch"
            )
        witness_occurrence_by_request = {
            (str(occurrence["kind"]), str(occurrence["request_id"])): occurrence
            for occurrence in occurrences
        }
        witness_result_by_occurrence = {
            str(event["occurrence_id"]): event
            for event in witness_events
            if event.get("event_type") == "invocation.result"
        }
        if not isinstance(repository_events, list):
            raise BootArtifactReviewError(
                "completed invocation repository bindings are missing"
            )
        binding_rows = [
            event
            for event in repository_events
            if isinstance(event, dict)
            and event.get("event_type") == _INVOCATION_BINDING_EVENT
        ]
        try:
            binding_pairs = [
                (event, _validated_invocation_binding(event.get("payload")))
                for event in binding_rows
            ]
            binding_pairs.sort(key=lambda item: item[1].intent_sequence_no)
            bindings = [binding for _, binding in binding_pairs]
            if any(
                row.get("process_id") != binding.identity.process_id
                for row, binding in binding_pairs
            ):
                raise _InvocationWitnessError(
                    "canonical invocation binding process mismatch"
                )
            _validate_witness_binding_prefix(witness_events, bindings)
            canonical_process_by_id = {
                str(process.get("process_id")): process
                for process in processes
                if isinstance(process, dict)
            }
            canonical_roots = [
                process
                for process in canonical_process_by_id.values()
                if process.get("parent_process_id") is None
            ]
            if len(canonical_roots) != 1:
                raise _InvocationWitnessError(
                    "canonical invocation binding root is invalid"
                )
            canonical_root_id = str(canonical_roots[0]["process_id"])
            for binding in bindings:
                process = canonical_process_by_id.get(binding.identity.process_id)
                checkpoint = (
                    process.get("checkpoint") if isinstance(process, dict) else None
                )
                raw = process.get("raw") if isinstance(process, dict) else None
                if (
                    not isinstance(process, dict)
                    or not isinstance(checkpoint, dict)
                    or binding.identity.root_process_id != canonical_root_id
                    or binding.identity.witness_generation_id
                    != _witness_generation_id(canonical_root_id)
                    or binding.identity.run_id
                    != checkpoint.get("orchestration_run_id")
                ):
                    raise _InvocationWitnessError(
                        "canonical invocation binding identity mismatch"
                    )
                if binding.identity.kind == "director":
                    valid_process = (
                        binding.identity.process_id == canonical_root_id
                        and binding.identity.request_id == "request_boot_director"
                    )
                else:
                    valid_process = (
                        process.get("parent_process_id") == canonical_root_id
                        and isinstance(raw, dict)
                        and raw.get("durable_request_id")
                        == binding.identity.request_id
                    )
                if not valid_process:
                    raise _InvocationWitnessError(
                        "canonical invocation binding process mismatch"
                    )
        except (TypeError, ValueError, _InvocationWitnessError) as exc:
            raise BootArtifactReviewError(
                "completed invocation witness repository binding is invalid"
            ) from exc
    if blackboard.get("dossier_id") != signal.get("dossier_id"):
        raise BootArtifactReviewError("persisted blackboard dossier anchor mismatch")
    blackboard_rows = blackboard.get("observations")
    sequence_no = blackboard.get("sequence_no")
    if (
        not isinstance(blackboard_rows, list)
        or not isinstance(sequence_no, int)
        or sequence_no != len(blackboard_rows)
    ):
        raise BootArtifactReviewError("persisted blackboard sequence is invalid")
    observation_payloads: list[dict[str, Any]] = []
    experiment_observations: list[dict[str, str]] = []
    observation_by_evidence: dict[str, dict[str, Any]] = {}
    for expected_sequence, row in enumerate(blackboard_rows, start=1):
        if not isinstance(row, dict) or row.get("sequence_no") != expected_sequence:
            raise BootArtifactReviewError("persisted blackboard observation order changed")
        payload = {
            name: row.get(name)
            for name in (
                "chunk_id",
                "dossier_id",
                "evidence_ids",
                "observation_id",
                "observation_type",
                "source_ref",
                "text",
            )
        }
        if (
            not isinstance(payload["evidence_ids"], (list, tuple))
            or len(payload["evidence_ids"]) != 1
            or any(value is None for value in payload.values())
        ):
            raise BootArtifactReviewError("persisted blackboard observation is incomplete")
        payload["evidence_ids"] = list(payload["evidence_ids"])
        if row.get("observation_sha256") != _sha256(payload):
            raise BootArtifactReviewError("persisted blackboard observation hash mismatch")
        passage = {
            "chunk_id": payload["chunk_id"],
            "evidence_ids": payload["evidence_ids"],
            "observation_id": payload["observation_id"],
            "source_ref": payload["source_ref"],
            "text": payload["text"],
        }
        if row.get("passage_anchor_sha256") != _sha256(passage):
            raise BootArtifactReviewError("persisted blackboard passage anchor mismatch")
        observation_payloads.append(payload)
        evidence_id = str(payload["evidence_ids"][0])
        if evidence_id in observation_by_evidence:
            raise BootArtifactReviewError("persisted blackboard evidence is duplicated")
        observation_by_evidence[evidence_id] = row
        experiment_observations.append(
            {
                "chunk_id": str(payload["chunk_id"]),
                "evidence_id": evidence_id,
                "observation_id": str(payload["observation_id"]),
                "source_ref": str(payload["source_ref"]),
                "text": str(payload["text"]),
            }
        )
    blackboard_payload = {
        "dossier_id": blackboard["dossier_id"],
        "observations": observation_payloads,
        "sequence_no": sequence_no,
    }
    if blackboard.get("snapshot_sha256") != _sha256(blackboard_payload):
        raise BootArtifactReviewError("persisted blackboard snapshot hash mismatch")
    expected_observations = _fixture_observations(signal)
    if experiment_observations != expected_observations:
        raise BootArtifactReviewError("persisted blackboard observations were altered")

    process_by_id = {
        str(process.get("process_id")): process
        for process in processes
        if isinstance(process, dict)
    }
    roles = {
        str(process.get("raw", {}).get("boot_role")): process
        for process in processes
        if isinstance(process, dict) and isinstance(process.get("raw"), dict)
    }
    reviewed_contexts: list[dict[str, Any]] = []
    reviewed_roles = {
        "critic",
        "evidence_analyst",
        "experiment",
        "followup_research",
    }
    for process in processes:
        if not isinstance(process, dict):
            continue
        checkpoint = process.get("checkpoint")
        if not isinstance(checkpoint, dict):
            continue
        anchor = checkpoint.get("blackboard_anchor")
        frozen_sequence = checkpoint.get("blackboard_sequence")
        context_receipt = checkpoint.get("context_receipt_sha256")
        if anchor is None and frozen_sequence is None and context_receipt is None:
            continue
        if (
            not isinstance(anchor, str)
            or not isinstance(frozen_sequence, int)
            or frozen_sequence < 0
            or frozen_sequence > sequence_no
            or not isinstance(context_receipt, str)
            or not context_receipt
        ):
            raise BootArtifactReviewError("process context anchors are incomplete")
        frozen_payload = {
            "dossier_id": blackboard["dossier_id"],
            "observations": observation_payloads[:frozen_sequence],
            "sequence_no": frozen_sequence,
        }
        if anchor != _sha256(frozen_payload):
            raise BootArtifactReviewError("process blackboard context anchor mismatch")
        expected_context_id = f"blackboard:{frozen_sequence}:{anchor[:16]}"
        if process.get("context_snapshot_id") != expected_context_id:
            raise BootArtifactReviewError("process context snapshot anchor mismatch")
        receipt = checkpoint.get("orchestration_receipt")
        if process.get("state") == "completed_validated":
            if not isinstance(receipt, dict):
                raise BootArtifactReviewError("validated process has no runtime receipt")
            expected_receipt_anchors = {
                "attempt_id": checkpoint.get("attempt_id"),
                "blackboard_anchor": anchor,
                "context_receipt_sha256": context_receipt,
                "process_id": process.get("process_id"),
                "run_id": checkpoint.get("orchestration_run_id"),
            }
            if any(
                receipt.get(name) != value
                for name, value in expected_receipt_anchors.items()
            ):
                raise BootArtifactReviewError("runtime receipt context anchor mismatch")
            receipt_payload = {
                key: value
                for key, value in receipt.items()
                if key != "receipt_sha256"
            }
            if receipt.get("receipt_sha256") != _sha256(receipt_payload):
                raise BootArtifactReviewError("runtime receipt hash mismatch")
        raw = process.get("raw")
        role = raw.get("boot_role") if isinstance(raw, dict) else None
        if role in reviewed_roles:
            reviewed_contexts.append(
                {
                    "blackboard_anchor": anchor,
                    "blackboard_sequence": frozen_sequence,
                    "context_receipt_sha256": context_receipt,
                    "process_id": process["process_id"],
                }
            )

    receipt_by_role: dict[str, dict[str, Any]] = {}
    for receipt in worker_receipts:
        if not isinstance(receipt, dict):
            raise BootArtifactReviewError("persisted worker receipt is invalid")
        role = str(receipt.get("role"))
        process = process_by_id.get(str(receipt.get("process_id")))
        if role in receipt_by_role or not isinstance(process, dict):
            raise BootArtifactReviewError("persisted worker receipt identity is invalid")
        checkpoint = process.get("checkpoint")
        output = receipt.get("output")
        if not isinstance(checkpoint, dict) or not isinstance(output, dict):
            raise BootArtifactReviewError("persisted worker receipt output is missing")
        expected_request_id = f"request_boot_{role}"
        if (
            receipt.get("request_id") != expected_request_id
            or process.get("raw", {}).get("durable_request_id") != expected_request_id
            or receipt.get("output_sha256") != _sha256(output)
        ):
            raise BootArtifactReviewError("persisted worker receipt anchor mismatch")
        for name, checkpoint_name in (
            ("attempt_id", "attempt_id"),
            ("blackboard_anchor", "blackboard_anchor"),
            ("blackboard_sequence", "blackboard_sequence"),
            ("context_receipt_sha256", "context_receipt_sha256"),
            ("run_id", "orchestration_run_id"),
        ):
            if receipt.get(name) != checkpoint.get(checkpoint_name):
                raise BootArtifactReviewError("worker receipt context anchor mismatch")
        receipt_by_role[role] = receipt

    director_rows = [
        decision
        for decision in decisions or []
        if isinstance(decision, dict)
        and decision.get("operation") == "director.workflow_planned"
    ]
    if len(director_rows) != 1:
        raise BootArtifactReviewError("durable director receipt is missing")
    director_raw = director_rows[0].get("raw")
    director_output = (
        director_raw.get("model_output")
        if isinstance(director_raw, dict)
        else None
    )
    if (
        not isinstance(director_output, dict)
        or director_raw.get("request_id") != "request_boot_director"
        or director_raw.get("output_sha256") != _sha256(director_output)
    ):
        raise BootArtifactReviewError("durable director output anchor mismatch")
    live_mode = director_raw.get("execution_kind") == "live_provider"
    if live_mode:
        try:
            _validate_live_model_output(director_output)
        except (_LiveProviderUnavailable, ValueError) as exc:
            raise BootArtifactReviewError("live director provenance is invalid") from exc
    elif (
        director_raw.get("execution_kind") != "deterministic_simulation"
        or not _forbidden_live_output(director_output)
    ):
        raise BootArtifactReviewError("deterministic director provenance is invalid")
    for role, receipt in receipt_by_role.items():
        execution_kind = receipt.get("execution_kind")
        output = receipt.get("output")
        if live_mode and _forbidden_live_output(output):
            raise BootArtifactReviewError(
                "live worker output has forbidden provenance"
            )
        if live_mode and role == "critic":
            model_output = output.get("model_output") if isinstance(output, dict) else None
            try:
                validated = _validate_live_model_output(model_output)
            except (_LiveProviderUnavailable, ValueError) as exc:
                raise BootArtifactReviewError("live critic provenance is invalid") from exc
            if (
                execution_kind != "live_provider"
                or receipt.get("provider_provenance") != validated.get("_ai")
            ):
                raise BootArtifactReviewError("live critic receipt provenance mismatch")
        elif live_mode:
            if execution_kind != "deterministic_algorithm":
                raise BootArtifactReviewError(
                    "deterministic worker masqueraded as live provider"
                )
            if "provider_provenance" in receipt:
                raise BootArtifactReviewError(
                    "deterministic worker has provider provenance"
                )
        elif execution_kind != "deterministic_simulation":
            raise BootArtifactReviewError("simulation worker provenance is invalid")

    if len(experiments) != 1 or not isinstance(experiments[0], dict):
        raise BootArtifactReviewError("exactly one persisted experiment is required")
    experiment = experiments[0]
    fixture_experiment = signal.get("experiment")
    if not isinstance(fixture_experiment, Mapping):
        raise BootArtifactReviewError("locked experiment fixture is missing")
    relevant_ids = {
        str(item) for item in fixture_experiment["relevant_evidence_ids"]
    }
    claim_tokens = set(re.findall(r"[a-z0-9]+", str(signal["title"]).lower()))
    query_tokens = set(
        re.findall(r"[a-z0-9]+", str(fixture_experiment["query"]).lower())
    )
    baseline_ids = sorted(
        row["evidence_id"]
        for row in experiment_observations
        if claim_tokens
        <= set(re.findall(r"[a-z0-9]+", row["text"].lower()))
    )
    candidate_ids = sorted(
        row["evidence_id"]
        for row in experiment_observations
        if len(
            query_tokens
            & set(re.findall(r"[a-z0-9]+", row["text"].lower()))
        )
        >= 2
    )

    def expected_result(policy_id: str, retrieved_ids: list[str]) -> dict[str, Any]:
        hits = len(set(retrieved_ids) & relevant_ids)
        return {
            "policy_id": policy_id,
            "recall": round(hits / len(relevant_ids), 6),
            "relevant_hit_count": hits,
            "retrieved_evidence_ids": retrieved_ids,
        }

    baseline = expected_result(
        str(fixture_experiment["baseline_id"]),
        baseline_ids,
    )
    candidate = expected_result(
        str(fixture_experiment["candidate_id"]),
        candidate_ids,
    )
    delta = round(float(candidate["recall"]) - float(baseline["recall"]), 6)
    expected_experiment = {
        "decision": "keep" if delta > 0 else "revise",
        "experiment_id": "experiment_boot_retrieval",
        "inputs": {
            "baseline_id": str(fixture_experiment["baseline_id"]),
            "candidate_id": str(fixture_experiment["candidate_id"]),
            "query": str(fixture_experiment["query"]),
            "raw_observations": experiment_observations,
            "raw_observations_sha256": _sha256(experiment_observations),
            "relevant_evidence_ids": sorted(relevant_ids),
        },
        "metric": {
            "baseline_recall": baseline["recall"],
            "candidate_recall": candidate["recall"],
            "delta": delta,
            "name": "recall",
        },
        "results": {"baseline": baseline, "candidate": candidate},
    }
    persisted_experiment = {
        key: value
        for key, value in experiment.items()
        if key != "process_id"
    }
    if _canonical_json(persisted_experiment) != _canonical_json(expected_experiment):
        raise BootArtifactReviewError(
            "persisted experiment metric or decision contradicts reconstruction"
        )
    if require_proposal:
        director_occurrence = witness_occurrence_by_request[
            ("director", "request_boot_director")
        ]
        director_result = witness_result_by_occurrence.get(
            str(director_occurrence["occurrence_id"])
        )
        expected_director_anchors = {
            "invocation_intent_sha256": director_occurrence[
                "intent_event_sha256"
            ],
            "invocation_occurrence_id": director_occurrence["occurrence_id"],
            "invocation_result_event_sha256": director_occurrence[
                "result_event_sha256"
            ],
        }
        if (
            not isinstance(director_result, dict)
            or director_result.get("result") != director_output
            or any(
                director_raw.get(name) != value
                for name, value in expected_director_anchors.items()
            )
        ):
            raise BootArtifactReviewError(
                "director receipt does not match invocation witness"
            )
        for role, receipt in receipt_by_role.items():
            request_id = f"request_boot_{role}"
            occurrence = witness_occurrence_by_request[("worker", request_id)]
            result_event = witness_result_by_occurrence.get(
                str(occurrence["occurrence_id"])
            )
            expected_anchors = {
                "invocation_intent_sha256": occurrence[
                    "intent_event_sha256"
                ],
                "invocation_occurrence_id": occurrence["occurrence_id"],
                "invocation_result_event_sha256": occurrence[
                    "result_event_sha256"
                ],
            }
            expected_dispatch = {
                "blockers": receipt.get("blockers"),
                "evidence_ids": receipt.get("evidence_ids"),
                "execution_kind": receipt.get("execution_kind"),
                "output": receipt.get("output"),
                "status": receipt.get("status"),
            }
            if "provider_provenance" in receipt:
                expected_dispatch["provider_provenance"] = receipt[
                    "provider_provenance"
                ]
            if (
                not isinstance(result_event, dict)
                or result_event.get("result") != expected_dispatch
                or any(
                    receipt.get(name) != value
                    for name, value in expected_anchors.items()
                )
            ):
                raise BootArtifactReviewError(
                    "worker receipt does not match invocation witness"
                )
    roots = [
        process
        for process in processes
        if isinstance(process, dict) and process.get("parent_process_id") is None
    ]
    expected_root_evidence = sorted(str(item) for item in signal["evidence_ids"])
    if (
        len(roots) != 1
        or sorted(str(item) for item in roots[0].get("evidence_ids", []))
        != expected_root_evidence
    ):
        raise BootArtifactReviewError("required evidence missing from root process")
    available_evidence = {
        str(evidence_id)
        for process in processes
        if isinstance(process, dict) and isinstance(process.get("evidence_ids"), list)
        for evidence_id in process["evidence_ids"]
    }
    missing = sorted(relevant_ids - available_evidence)
    if missing:
        raise BootArtifactReviewError(
            "required evidence missing: " + ",".join(missing)
        )
    if relevant_ids - set(observation_by_evidence):
        raise BootArtifactReviewError("required evidence has no blackboard observation")
    for role in ("evidence_analyst", "critic", "followup_research", "experiment"):
        process = roles.get(role)
        if not isinstance(process, dict) or process.get("state") != "completed_validated":
            raise BootArtifactReviewError(f"required child process is not validated: {role}")
    if not isinstance(decisions, list) or not any(
        isinstance(decision, dict)
        and decision.get("operation") == "critic.research_gap_found"
        for decision in decisions
    ):
        raise BootArtifactReviewError("bounded critic revision is missing")
    open_reservations, duplicates = _syscall_counts(snapshot)
    if open_reservations:
        raise BootArtifactReviewError("governed syscall reservation remains open")
    if duplicates:
        raise BootArtifactReviewError("governed syscall executed more than once")
    followup_output = receipt_by_role.get("followup_research", {}).get("output")
    evidence_observation = (
        followup_output.get("evidence_observation")
        if isinstance(followup_output, dict)
        else None
    )
    mechanism = observation_by_evidence.get("evidence_boot_mechanism")
    if not isinstance(evidence_observation, dict) or not isinstance(mechanism, dict):
        raise BootArtifactReviewError("follow-up blackboard observation is missing")
    expected_mechanism = {
        name: mechanism[name]
        for name in (
            "chunk_id",
            "dossier_id",
            "evidence_ids",
            "observation_id",
            "observation_type",
            "source_ref",
            "text",
        )
    }
    expected_mechanism["evidence_ids"] = list(expected_mechanism["evidence_ids"])
    expected_mechanism["observation_sha256"] = _sha256(expected_mechanism)
    if evidence_observation != expected_mechanism:
        raise BootArtifactReviewError("follow-up observation is not blackboard anchored")

    review_result = {
        "blackboard_snapshot_sha256": blackboard["snapshot_sha256"],
        "context_anchor_set_sha256": _sha256(
            sorted(reviewed_contexts, key=lambda item: item["process_id"])
        ),
        "experiment_id": expected_experiment["experiment_id"],
        "experiment_sha256": _sha256(expected_experiment),
        "metric_sha256": _sha256(expected_experiment["metric"]),
        "observation_sha256_by_evidence": {
            evidence_id: observation_by_evidence[evidence_id]["observation_sha256"]
            for evidence_id in sorted(relevant_ids)
        },
        "passage_anchor_sha256_by_evidence": {
            evidence_id: observation_by_evidence[evidence_id][
                "passage_anchor_sha256"
            ]
            for evidence_id in sorted(relevant_ids)
        },
        "required_evidence_ids": sorted(relevant_ids),
        "status": "passed",
    }
    if require_proposal:
        reviews = snapshot.get("artifact_reviews")
        proposals = snapshot.get("proposals")
        if not isinstance(reviews, list) or len(reviews) != 1:
            raise BootArtifactReviewError("persisted artifact review is missing")
        if reviews[0].get("status") != "passed":
            raise BootArtifactReviewError("persisted artifact review did not pass")
        persisted_review = {
            key: value
            for key, value in reviews[0].items()
            if key != "process_id"
        }
        if _canonical_json(persisted_review) != _canonical_json(review_result):
            raise BootArtifactReviewError(
                "persisted artifact review anchors do not match durable state"
            )
        if not isinstance(proposals, list) or len(proposals) != 1:
            raise BootArtifactReviewError("Stage A proposal is missing")
        proposal = proposals[0]
        if (
            proposal.get("state") != "proposed"
            or proposal.get("promotion_allowed") is not False
            or proposal.get("patch_ref") is not None
        ):
            raise BootArtifactReviewError("Stage A proposal attempted promotion")
        if set(receipt_by_role) != {
            "artifact_review",
            "critic",
            "evidence_analyst",
            "experiment",
            "followup_research",
            "system_improvement",
        }:
            raise BootArtifactReviewError("complete worker receipt set is missing")
    return review_result


def _timeline_rows(
    snapshot: Mapping[str, object],
    root_process_id: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    interrupts = snapshot.get("interrupts")
    if isinstance(interrupts, list):
        for interrupt in interrupts:
            if not isinstance(interrupt, dict):
                continue
            if interrupt.get("consumed_by_process_id") != root_process_id:
                continue
            rows.append(
                {
                    "event_type": "interrupt.observed",
                    "payload": {
                        "interrupt_id": interrupt["interrupt_id"],
                        "source_ref": interrupt["source_ref"],
                    },
                    "source": "research_interrupts",
                }
            )
            rows.append(
                {
                    "event_type": "interrupt.queued",
                    "payload": {
                        "dossier_id": interrupt["dossier_id"],
                        "interrupt_id": interrupt["interrupt_id"],
                    },
                    "source": "research_interrupts",
                }
            )
    events = snapshot.get("events")
    if not isinstance(events, list):
        return rows
    for event in events:
        if not isinstance(event, dict) or event.get("process_id") != root_process_id:
            continue
        event_type = str(event.get("event_type") or "")
        if event_type == "process.created" or event.get("actor_id") == _BOOT_ACTOR_ID:
            if event_type.startswith("boot."):
                continue
            rows.append(
                {
                    "event_type": event_type,
                    "payload": event.get("payload", {}),
                    "source": "research_process_events",
                }
            )
            continue
        if event_type == "orchestration.receipt_reconciled":
            payload = event.get("payload")
            if isinstance(payload, dict) and payload.get("status") == "completed_validated":
                rows.append(
                    {
                        "event_type": "process.completed_validated",
                        "payload": {
                            "receipt_sha256": payload.get("receipt_sha256"),
                            "run_id": payload.get("run_id"),
                        },
                        "source": "research_process_events",
                    }
                )
    return rows


def _report_markdown(
    *,
    manifest: BootManifest,
    snapshot: Mapping[str, object],
) -> str:
    experiments = snapshot.get("experiments")
    proposals = snapshot.get("proposals")
    experiment = experiments[0] if isinstance(experiments, list) and experiments else {}
    proposal = proposals[0] if isinstance(proposals, list) and proposals else {}
    inputs = experiment.get("inputs", {}) if isinstance(experiment, dict) else {}
    results = experiment.get("results", {}) if isinstance(experiment, dict) else {}
    baseline = results.get("baseline", {}) if isinstance(results, dict) else {}
    candidate = results.get("candidate", {}) if isinstance(results, dict) else {}
    lines = [
        "# Research OS Microkernel Boot",
        "",
        f"- Status: `{manifest.status}`",
        f"- Simulation only: `{str(manifest.simulation_only).lower()}`",
        f"- Canonical state SHA-256: `{manifest.canonical_state_sha256}`",
        f"- Invocation witness SHA-256: `{manifest.invocation_witness_sha256}`",
        f"- Root process: `{manifest.root_process_id or 'none'}`",
        f"- Child processes: `{manifest.child_process_count}`",
        "",
        "## Durable Route",
        "",
    ]
    lines.extend(f"1. `{event_type}`" for event_type in manifest.event_types)
    lines.extend(
        [
            "",
            "## Retrieval Experiment",
            "",
            f"- Baseline: `{inputs.get('baseline_id', 'not_run')}`",
            f"- Baseline recall: `{baseline.get('recall', 'not_run')}`",
            f"- Candidate: `{inputs.get('candidate_id', 'not_run')}`",
            f"- Candidate recall: `{candidate.get('recall', 'not_run')}`",
            f"- Decision: `{manifest.experiment_decision or 'not_run'}`",
            "",
            "## Artifact Review",
            "",
            (
                "Persisted evidence, experiment observations, syscall receipts, "
                "and recall values were reviewed before final rendering."
                if manifest.status == "completed_validated"
                else "Final artifact review has not completed."
            ),
            "",
            "## System Improvement",
            "",
            f"- Proposal state: `{proposal.get('state', 'not_run')}`",
            f"- Promotion allowed: `{proposal.get('promotion_allowed', False)}`",
            "- Stage A proposal only; no patch was promoted.",
            "",
        ]
    )
    return "\n".join(lines)


def _render_artifacts(
    *,
    root: Path,
    snapshot: dict[str, object],
    status: str,
    simulation_only: bool,
    root_process_id: str,
    probe: _ProbeCounter,
    artifact_names: Sequence[str],
) -> BootManifest:
    if status == "completed_validated":
        _review_snapshot(
            snapshot,
            require_proposal=True,
            signal=_load_signal(),
        )
    canonical_state_sha256 = _sha256(snapshot)
    timeline = _timeline_rows(snapshot, root_process_id)
    processes = snapshot.get("processes")
    decisions = snapshot.get("cognitive_decisions")
    experiments = snapshot.get("experiments")
    invocation_witness = snapshot.get("invocation_witness")
    invocation_witness_sha256 = (
        str(invocation_witness.get("witness_sha256") or "")
        if isinstance(invocation_witness, dict)
        else ""
    )
    child_count = (
        sum(
            1
            for process in processes
            if isinstance(process, dict)
            and process.get("parent_process_id") == root_process_id
        )
        if isinstance(processes, list)
        else 0
    )
    critic_revisions = (
        sum(
            1
            for decision in decisions
            if isinstance(decision, dict)
            and decision.get("operation") == "critic.research_gap_found"
        )
        if isinstance(decisions, list)
        else 0
    )
    experiment_decision = ""
    if isinstance(experiments, list) and experiments and isinstance(experiments[0], dict):
        experiment_decision = str(experiments[0].get("decision") or "")
    open_reservations, duplicate_syscalls = _syscall_counts(snapshot)
    output_paths = tuple(sorted(str(root / name) for name in artifact_names))
    manifest = BootManifest(
        status=status,
        simulation_only=simulation_only,
        event_types=tuple(str(row["event_type"]) for row in timeline),
        child_process_count=child_count,
        critic_revision_count=critic_revisions,
        experiment_decision=experiment_decision,
        invocation_witness_sha256=invocation_witness_sha256,
        output_paths=output_paths,
        canonical_state_sha256=canonical_state_sha256,
        duplicate_syscall_count=duplicate_syscalls,
        director_invocation_count=probe.count("director"),
        worker_invocation_count=probe.count("worker"),
        open_reservation_count=open_reservations,
        root_process_id=root_process_id,
    )
    process_tree = {
        **snapshot,
        "canonical_state_sha256": canonical_state_sha256,
        "root_process_id": root_process_id,
    }
    _write_json(root / "microkernel-process-tree.json", process_tree)
    timeline_text = "".join(
        _canonical_json({"ordinal": index, **row}) + "\n"
        for index, row in enumerate(timeline, start=1)
    )
    _atomic_write_text(root / "microkernel-timeline.jsonl", timeline_text)
    _atomic_write_text(
        root / "microkernel-boot-report.md",
        _report_markdown(manifest=manifest, snapshot=snapshot),
    )
    _write_json(root / "microkernel-boot-manifest.json", manifest.to_payload())
    return manifest


def run_boot_simulation(
    root: Path,
    *,
    live_provider: bool = False,
    stop_after_event: str | None = None,
) -> BootManifest:
    if not isinstance(root, Path):
        raise TypeError("root must be pathlib.Path")
    if not isinstance(live_provider, bool):
        raise TypeError("live_provider must be a boolean")
    root.mkdir(parents=True, exist_ok=True)
    contract_config = _load_contract()
    if (
        stop_after_event is not None
        and stop_after_event not in _crash_injection_points(contract_config)
    ):
        raise ValueError("unsupported restart injection event")
    probe = _ProbeCounter(root / _BOOT_PROBE_NAME)
    connection, repository = _open_repository(root)
    try:
        persisted_root = _find_root_process(repository)
        try:
            _validate_repository_witness_binding(
                repository,
                probe,
                persisted_root,
            )
        except _InvocationWitnessError as exc:
            raise BootArtifactReviewError(
                "invocation witness repository binding check failed"
            ) from exc
        if live_provider and not _live_provider_ready():
            return _render_artifacts(
                root=root,
                snapshot=build_kernel_snapshot(repository),
                status="blocked_model_unavailable",
                simulation_only=False,
                root_process_id="",
                probe=probe,
                artifact_names=contract_config["artifacts"],
            )
        persisted_snapshot = build_kernel_snapshot(repository)
        persisted_mode = _persisted_director_mode(persisted_snapshot)
        requested_mode = "live" if live_provider else "simulation"
        if persisted_mode is not None and persisted_mode != requested_mode:
            return _render_artifacts(
                root=root,
                snapshot=persisted_snapshot,
                status="failed_quality_gate",
                simulation_only=persisted_mode == "simulation",
                root_process_id=(persisted_root.id if persisted_root is not None else ""),
                probe=probe,
                artifact_names=contract_config["artifacts"],
            )
        signal = _load_signal()
        try:
            blackboard = ResearchBlackboard(root / _BOOT_BLACKBOARD_NAME)
        except ValueError as exc:
            if persisted_root is not None:
                raise BootArtifactReviewError(
                    "persisted blackboard integrity check failed"
                ) from exc
            raise
        if persisted_root is None:
            _seed_blackboard(blackboard, signal)
        lease_broker = LeaseBroker(
            repository,
            now=lambda: _FIXED_NOW,
            id_factory=_LeaseIdFactory(repository),
            privacy_scopes=("public",),
        )
        root_process = _initialize_root_process(repository, lease_broker, signal)
        scheduler = ResearchScheduler(repository, now=lambda: _FIXED_NOW)
        director = _BootDirector(
            repository=repository,
            signal=signal,
            probe=probe,
            live_provider=live_provider,
            artifact_dir=root / ".microkernel-live-provider",
            stop_after_event=stop_after_event,
        )
        factory = _BootOrchestratorFactory(
            repository=repository,
            scheduler=scheduler,
            lease_broker=lease_broker,
            blackboard=blackboard,
            director=director,
            signal=signal,
            contract_config=contract_config,
            probe=probe,
            live_provider=live_provider,
            artifact_dir=root / ".microkernel-live-provider",
            stop_after_event=stop_after_event,
        )
        runtime = MicrokernelRuntime(
            repository=_ProcessScopedRepository(repository, root_process.id),
            scheduler=scheduler,
            lease_broker=lease_broker,
            director=director,
            orchestrator_factory=factory,
            blackboard=blackboard,
            now=lambda: _FIXED_NOW,
            runtime_id="runtime_research_os_boot",
        )
        interrupted = False
        try:
            runtime.tick(limit=1)
        except _InjectedRestart:
            interrupted = True
        stored_root = repository.get_process(root_process.id)
        status = "interrupted_resumable" if interrupted else stored_root.state.value
        try:
            _validate_repository_witness_binding(
                repository,
                probe,
                stored_root,
            )
        except _InvocationWitnessError as exc:
            raise BootArtifactReviewError(
                "invocation witness repository binding check failed"
            ) from exc
        try:
            invocation_witness = probe.snapshot(
                required=status == "completed_validated"
            )
        except _InvocationWitnessError as exc:
            if status == "completed_validated":
                raise BootArtifactReviewError(
                    "invocation witness integrity check failed"
                ) from exc
            raise
        snapshot = build_kernel_snapshot(
            repository,
            blackboard=blackboard,
            dossier_id=str(signal["dossier_id"]),
            invocation_witness=invocation_witness,
        )
        return _render_artifacts(
            root=root,
            snapshot=snapshot,
            status=status,
            simulation_only=not live_provider,
            root_process_id=stored_root.id,
            probe=probe,
            artifact_names=contract_config["artifacts"],
        )
    finally:
        connection.close()


__all__ = [
    "BOOT_STATE_DB_NAME",
    "BootArtifactReviewError",
    "BootManifest",
    "run_boot_simulation",
]
