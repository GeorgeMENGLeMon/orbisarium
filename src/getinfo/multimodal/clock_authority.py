from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import math
import os
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_SIGNING_KEY_ENV = "GETINFO_MULTIMODAL_CLOCK_SIGNING_KEY"
_LEDGER_PATH_ENV = "GETINFO_MULTIMODAL_CLOCK_LEDGER_PATH"
_LEDGER_SCHEMA_VERSION = 1
_GENESIS_SHA256 = "0" * 64
_LEDGER_KEYS = {
    "schema_version",
    "authority_id",
    "ledger_sequence",
    "previous_record_sha256",
    "record_type",
    "run_id",
    "payload",
    "record_sha256",
    "authority_tag",
}


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_clock_sha256(value: object) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def terminal_decision_sha256(
    *,
    status: str,
    blockers: Sequence[str],
    selection_sha256: str | None,
    attempted_selection_sha256: str | None,
    queued_request_sha256: str | None,
    capability_receipt_sha256s: Sequence[str],
    review_decision_sha256: str | None = None,
) -> str:
    payload: dict[str, object] = {
        "status": status,
        "blockers": list(blockers),
        "selection_sha256": (
            selection_sha256
            if selection_sha256 is not None
            else attempted_selection_sha256
        ),
        "queued_request_sha256": queued_request_sha256,
        "capability_receipt_sha256s": list(
            capability_receipt_sha256s
        ),
    }
    if review_decision_sha256 is not None:
        payload["review_decision_sha256"] = review_decision_sha256
    return canonical_clock_sha256(payload)


def clock_timeline_sha256(
    *,
    estimate_sha256s: Sequence[str],
    call_sha256s: Sequence[str],
    terminal_decision_sha256: str,
) -> str:
    return canonical_clock_sha256(
        {
            "estimate_sha256s": list(estimate_sha256s),
            "call_sha256s": list(call_sha256s),
            "terminal_decision_sha256": terminal_decision_sha256,
        }
    )


@dataclass(frozen=True, slots=True)
class _GovernedTerminalOutcome:
    status: str
    blockers: tuple[str, ...]
    request_sha256: str | None
    selection_sha256: str | None
    attempted_selection_sha256: str | None
    queued_request_sha256: str | None
    capability_receipt_sha256s: tuple[str, ...]
    review_decision_sha256: str | None = None

    def __post_init__(self) -> None:
        generated_statuses = {
            "blocked_budget",
            "failed_provider",
            "failed_quality_gate",
            "queued_capability_unavailable",
            "selected",
        }
        artifact_statuses = {
            "blocked_budget",
            "blocked_capability",
            "completed_validated",
            "completed_with_gaps",
            "failed_provider",
            "failed_quality_gate",
        }
        allowed = (
            artifact_statuses
            if self.review_decision_sha256 is not None
            else generated_statuses
        )
        if self.status not in allowed:
            raise ValueError("terminal outcome status transition is not governed")
        if self.status == "selected":
            if (
                self.selection_sha256 is None
                or self.attempted_selection_sha256
                != self.selection_sha256
                or self.request_sha256 is not None
                or self.queued_request_sha256 is not None
                or self.blockers
            ):
                raise ValueError(
                    "selected terminal outcome transition is invalid"
                )
        elif self.selection_sha256 is not None:
            raise ValueError(
                "non-selected terminal outcome retained a selection"
            )
        if (
            self.attempted_selection_sha256 is not None
            and self.status != "blocked_budget"
            and self.status != "selected"
        ):
            raise ValueError(
                "terminal outcome has an invalid selection attempt"
            )
        if self.status == "queued_capability_unavailable":
            if (
                self.queued_request_sha256 is None
                or self.request_sha256 is None
            ):
                raise ValueError(
                    "queued terminal outcome lacks its governed request"
                )
        elif self.queued_request_sha256 is not None:
            raise ValueError(
                "non-queued terminal outcome retained a queued request"
            )
        digest_values = (
            self.request_sha256,
            self.selection_sha256,
            self.attempted_selection_sha256,
            self.queued_request_sha256,
            self.review_decision_sha256,
            *self.capability_receipt_sha256s,
        )
        if any(
            value is not None
            and (
                len(value) != 64
                or any(character not in "0123456789abcdef" for character in value)
            )
            for value in digest_values
        ):
            raise ValueError("terminal outcome identity hash is invalid")

    def phase_identity(self) -> tuple[str, str | None, str | None]:
        if self.attempted_selection_sha256 is not None:
            return "selection", None, self.attempted_selection_sha256
        if (
            self.status
            in {"blocked_budget", "queued_capability_unavailable"}
            and self.request_sha256 is not None
        ):
            return "request", self.request_sha256, None
        return "finalization", self.request_sha256, None


class _DurableLedger:
    def __init__(self, *, signing_key: bytes, path: Path) -> None:
        self._signing_key = signing_key
        self.path = path
        self.authority_id = hashlib.sha256(
            b"getinfo.multimodal.clock.v2\0" + signing_key
        ).hexdigest()

    @classmethod
    def from_environment(cls) -> _DurableLedger:
        raw_key = os.environ.get(_SIGNING_KEY_ENV, "").strip()
        raw_path = os.environ.get(_LEDGER_PATH_ENV, "").strip()
        if not raw_key or not raw_path:
            raise ValueError(
                "terminal clock authority runtime configuration is unavailable"
            )
        try:
            signing_key = bytes.fromhex(raw_key)
        except ValueError as exc:
            raise ValueError(
                "terminal clock authority signing key is invalid"
            ) from exc
        if len(signing_key) != 32:
            raise ValueError(
                "terminal clock authority signing key is invalid"
            )
        path = Path(raw_path)
        if not path.is_absolute():
            raise ValueError(
                "terminal clock authority ledger path must be absolute"
            )
        if not path.parent.is_dir():
            raise ValueError(
                "terminal clock authority ledger directory is unavailable"
            )
        if path.is_symlink():
            raise ValueError(
                "terminal clock authority ledger cannot be a symbolic link"
            )
        return cls(signing_key=signing_key, path=path)

    def append(
        self,
        *,
        record_type: str,
        run_id: str,
        payload: Mapping[str, object],
    ) -> dict[str, Any]:
        with self._locked_file(create=True, exclusive=True) as handle:
            records = self._read_and_verify_locked(handle)
            sequence = len(records)
            previous = (
                str(records[-1]["record_sha256"])
                if records
                else _GENESIS_SHA256
            )
            unsigned: dict[str, object] = {
                "schema_version": _LEDGER_SCHEMA_VERSION,
                "authority_id": self.authority_id,
                "ledger_sequence": sequence,
                "previous_record_sha256": previous,
                "record_type": record_type,
                "run_id": run_id,
                "payload": dict(payload),
            }
            record_sha256 = canonical_clock_sha256(unsigned)
            authenticated = {
                **unsigned,
                "record_sha256": record_sha256,
            }
            authority_tag = hmac.new(
                self._signing_key,
                _canonical_bytes(authenticated),
                hashlib.sha256,
            ).hexdigest()
            record = {
                **authenticated,
                "authority_tag": authority_tag,
            }
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical_bytes(record).decode("utf-8"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            return record

    def records(self) -> tuple[dict[str, Any], ...]:
        with self._locked_file(create=False, exclusive=False) as handle:
            return tuple(self._read_and_verify_locked(handle))

    def _locked_file(
        self,
        *,
        create: bool,
        exclusive: bool,
    ) -> Any:
        if not create and not self.path.is_file():
            raise ValueError(
                "terminal clock ledger is unavailable for this receipt"
            )
        flags = os.O_RDWR
        if create:
            flags |= os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(self.path, flags, 0o600)
        except OSError as exc:
            raise ValueError(
                "terminal clock ledger is unavailable"
            ) from exc
        try:
            os.fchmod(descriptor, 0o600)
            handle = os.fdopen(descriptor, "r+", encoding="utf-8")
        except Exception:
            os.close(descriptor)
            raise
        lock = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(handle.fileno(), lock)
        except Exception:
            handle.close()
            raise

        class _LockedFile:
            def __enter__(self) -> Any:
                return handle

            def __exit__(
                self,
                exc_type: object,
                exc: object,
                traceback: object,
            ) -> None:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                finally:
                    handle.close()

        return _LockedFile()

    def _read_and_verify_locked(
        self,
        handle: Any,
    ) -> list[dict[str, Any]]:
        handle.seek(0)
        records: list[dict[str, Any]] = []
        for line_number, raw_line in enumerate(handle, start=1):
            if not raw_line.endswith("\n"):
                raise ValueError(
                    "terminal clock ledger has an incomplete record"
                )
            try:
                raw_record = json.loads(raw_line)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "terminal clock ledger contains invalid JSON"
                ) from exc
            if (
                not isinstance(raw_record, dict)
                or set(raw_record) != _LEDGER_KEYS
            ):
                raise ValueError(
                    "terminal clock ledger record shape is invalid"
                )
            record = dict(raw_record)
            if record["schema_version"] != _LEDGER_SCHEMA_VERSION:
                raise ValueError(
                    "terminal clock ledger schema is unsupported"
                )
            if record["authority_id"] != self.authority_id:
                raise ValueError(
                    "terminal clock authority identity does not match "
                    "the deployment key"
                )
            expected_sequence = line_number - 1
            if record["ledger_sequence"] != expected_sequence:
                raise ValueError(
                    "terminal clock ledger sequence is not append-only"
                )
            expected_previous = (
                str(records[-1]["record_sha256"])
                if records
                else _GENESIS_SHA256
            )
            if record["previous_record_sha256"] != expected_previous:
                raise ValueError(
                    "terminal clock ledger hash chain is invalid"
                )
            if not isinstance(record["payload"], dict):
                raise ValueError(
                    "terminal clock ledger payload is invalid"
                )
            authenticated = {
                key: value
                for key, value in record.items()
                if key != "authority_tag"
            }
            unsigned = {
                key: value
                for key, value in authenticated.items()
                if key != "record_sha256"
            }
            expected_record_sha256 = canonical_clock_sha256(unsigned)
            if record["record_sha256"] != expected_record_sha256:
                raise ValueError(
                    "terminal clock ledger record hash is invalid"
                )
            expected_tag = hmac.new(
                self._signing_key,
                _canonical_bytes(authenticated),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(
                str(record["authority_tag"]),
                expected_tag,
            ):
                raise ValueError(
                    "terminal clock ledger authentication failed"
                )
            records.append(record)
        return records


class _OpaqueRunObservation:
    __slots__ = (
        "_authority",
        "_call_sha256s",
        "_clock",
        "_clock_record",
        "_estimate_sha256s",
        "_finished",
        "_last_clock_value",
        "_run_id",
        "_start_record",
        "_started_at",
        "_terminal_elapsed",
        "_trace_records",
    )

    def __init__(
        self,
        *,
        authority: _DurableLedger,
        clock: Callable[[], float],
    ) -> None:
        self._authority = authority
        self._clock = clock
        self._run_id = secrets.token_hex(32)
        self._started_at: float | None = None
        self._last_clock_value: float | None = None
        self._terminal_elapsed: float | None = None
        self._finished = False
        self._estimate_sha256s: list[str] = []
        self._call_sha256s: list[str] = []
        self._trace_records: list[dict[str, Any]] = []
        self._clock_record: dict[str, Any] | None = None
        self._start_record = authority.append(
            record_type="run_started",
            run_id=self._run_id,
            payload={"observation_version": "terminal-clock-v2"},
        )

    def __repr__(self) -> str:
        return "<opaque terminal clock observation>"

    def read_clock(self) -> float:
        if self._finished:
            raise ValueError("terminal clock observation is already closed")
        if self._terminal_elapsed is not None:
            assert self._last_clock_value is not None
            return self._last_clock_value
        try:
            current = float(self._clock())
        except StopIteration:
            if self._last_clock_value is None:
                raise ValueError(
                    "terminal clock source ended before the run started"
                )
            current = self._last_clock_value
        if not math.isfinite(current):
            raise ValueError("terminal clock source returned a non-finite value")
        if (
            self._last_clock_value is not None
            and current < self._last_clock_value
        ):
            raise ValueError("terminal clock source moved backwards")
        if self._started_at is None:
            self._started_at = current
        self._last_clock_value = current
        return current

    def observe_record(
        self,
        *,
        record_type: str,
        runtime_record: object,
        hash_field: str,
    ) -> None:
        if self._terminal_elapsed is not None or self._finished:
            raise ValueError(
                "terminal runtime trace cannot change after clock observation"
            )
        verify = getattr(runtime_record, "verify_integrity", None)
        if not callable(verify):
            raise TypeError("runtime trace record is not integrity-verifiable")
        verify()
        digest = getattr(runtime_record, hash_field, None)
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError("runtime trace record hash is invalid")
        trace_sequence = len(self._trace_records)
        ledger_record = self._authority.append(
            record_type=record_type,
            run_id=self._run_id,
            payload={
                "trace_sequence": trace_sequence,
                "runtime_record_sha256": digest,
            },
        )
        self._trace_records.append(ledger_record)
        if record_type == "estimate_observed":
            self._estimate_sha256s.append(digest)
        elif record_type == "call_observed":
            self._call_sha256s.append(digest)
        else:
            raise ValueError("runtime trace record type is not governed")

    def observe_terminal_clock(self) -> float:
        if self._finished:
            raise ValueError("terminal clock observation is already closed")
        if self._terminal_elapsed is not None:
            return self._terminal_elapsed
        current = self.read_clock()
        assert self._started_at is not None
        elapsed = max(0.0, current - self._started_at)
        self._clock_record = self._authority.append(
            record_type="terminal_clock_observed",
            run_id=self._run_id,
            payload={
                "elapsed_seconds": elapsed,
                "trace_sequence": len(self._trace_records),
            },
        )
        self._terminal_elapsed = elapsed
        return elapsed

    def issue_terminal_event(
        self,
        outcome: _GovernedTerminalOutcome,
    ) -> object:
        if self._finished:
            raise ValueError("terminal clock observation is already closed")
        elapsed = self.observe_terminal_clock()
        phase, request_sha256, selection_sha256 = (
            outcome.phase_identity()
        )
        terminal_decision = terminal_decision_sha256(
            status=outcome.status,
            blockers=outcome.blockers,
            selection_sha256=outcome.selection_sha256,
            attempted_selection_sha256=(
                outcome.attempted_selection_sha256
            ),
            queued_request_sha256=outcome.queued_request_sha256,
            capability_receipt_sha256s=(
                outcome.capability_receipt_sha256s
            ),
            review_decision_sha256=outcome.review_decision_sha256,
        )
        timeline = clock_timeline_sha256(
            estimate_sha256s=self._estimate_sha256s,
            call_sha256s=self._call_sha256s,
            terminal_decision_sha256=terminal_decision,
        )
        event_payload: dict[str, object] = {
            "sequence": len(self._trace_records),
            "phase": phase,
            "request_sha256": request_sha256,
            "selection_sha256": selection_sha256,
            "elapsed_seconds": elapsed,
            "timeline_sha256": timeline,
            "terminal_decision_sha256": terminal_decision,
        }
        assert self._clock_record is not None
        terminal_record = self._authority.append(
            record_type="terminal_event_issued",
            run_id=self._run_id,
            payload={
                "event_payload": event_payload,
                "start_record_sha256": self._start_record[
                    "record_sha256"
                ],
                "trace_record_sha256s": [
                    item["record_sha256"]
                    for item in self._trace_records
                ],
                "terminal_clock_record_sha256": self._clock_record[
                    "record_sha256"
                ],
                "estimate_sha256s": list(self._estimate_sha256s),
                "call_sha256s": list(self._call_sha256s),
            },
        )
        self._finished = True

        from getinfo.multimodal.models import TerminalBudgetEvent

        payload = {
            **event_payload,
            "authority_id": self._authority.authority_id,
            "authority_sequence": terminal_record["ledger_sequence"],
            "authority_tag": terminal_record["authority_tag"],
        }
        unhashed = TerminalBudgetEvent.model_construct(
            **payload,
            event_sha256="",
        )
        return TerminalBudgetEvent(
            **payload,
            event_sha256=unhashed.expected_record_sha256(),
        )


def _begin_run_observation(
    clock: Callable[[], float],
) -> _OpaqueRunObservation:
    return _OpaqueRunObservation(
        authority=_DurableLedger.from_environment(),
        clock=clock,
    )


def _observe_estimate_record(
    observation: _OpaqueRunObservation,
    record: object,
) -> None:
    if type(observation) is not _OpaqueRunObservation:
        raise TypeError("terminal clock observation is not authority-issued")
    observation.observe_record(
        record_type="estimate_observed",
        runtime_record=record,
        hash_field="estimate_sha256",
    )


def _read_run_clock(
    observation: _OpaqueRunObservation,
) -> float:
    if type(observation) is not _OpaqueRunObservation:
        raise TypeError("terminal clock observation is not authority-issued")
    return observation.read_clock()


def _observe_call_record(
    observation: _OpaqueRunObservation,
    record: object,
) -> None:
    if type(observation) is not _OpaqueRunObservation:
        raise TypeError("terminal clock observation is not authority-issued")
    observation.observe_record(
        record_type="call_observed",
        runtime_record=record,
        hash_field="call_sha256",
    )


def _observe_terminal_clock(
    observation: _OpaqueRunObservation,
) -> float:
    if type(observation) is not _OpaqueRunObservation:
        raise TypeError("terminal clock observation is not authority-issued")
    return observation.observe_terminal_clock()


def _issue_terminal_event(
    observation: _OpaqueRunObservation,
    outcome: _GovernedTerminalOutcome,
) -> object:
    if type(observation) is not _OpaqueRunObservation:
        raise TypeError("terminal clock observation is not authority-issued")
    if type(outcome) is not _GovernedTerminalOutcome:
        raise TypeError("terminal outcome transition is not governed")
    return observation.issue_terminal_event(outcome)


def verify_terminal_event(
    event_payload: Mapping[str, object],
    *,
    authority_id: str,
    authority_sequence: int,
    authority_tag: str,
) -> None:
    ledger = _DurableLedger.from_environment()
    records = ledger.records()
    if authority_id != ledger.authority_id:
        raise ValueError(
            "terminal clock authority is unavailable for this receipt"
        )
    if authority_sequence < 0 or authority_sequence >= len(records):
        raise ValueError(
            "terminal clock ledger does not contain this event"
        )
    terminal = records[authority_sequence]
    if (
        terminal["record_type"] != "terminal_event_issued"
        or terminal["authority_id"] != authority_id
        or not hmac.compare_digest(
            str(terminal["authority_tag"]),
            authority_tag,
        )
    ):
        raise ValueError(
            "terminal clock ledger rejected a replaced event"
        )
    terminal_payload = terminal["payload"]
    if terminal_payload.get("event_payload") != dict(event_payload):
        raise ValueError(
            "terminal clock ledger rejected a replaced event"
        )
    run_id = terminal["run_id"]
    run_records = tuple(
        record for record in records if record["run_id"] == run_id
    )
    if (
        len(run_records) < 3
        or run_records[0]["record_type"] != "run_started"
        or run_records[-1] != terminal
        or sum(
            item["record_type"] == "terminal_clock_observed"
            for item in run_records
        )
        != 1
        or sum(
            item["record_type"] == "terminal_event_issued"
            for item in run_records
        )
        != 1
    ):
        raise ValueError(
            "terminal clock ledger run trace is incomplete"
        )
    trace_records = tuple(
        item
        for item in run_records[1:-2]
        if item["record_type"]
        in {"estimate_observed", "call_observed"}
    )
    if len(trace_records) != len(run_records) - 3:
        raise ValueError(
            "terminal clock ledger runtime trace is invalid"
        )
    if tuple(
        item["payload"].get("trace_sequence")
        for item in trace_records
    ) != tuple(range(len(trace_records))):
        raise ValueError(
            "terminal clock ledger runtime trace is not immutable"
        )
    clock_record = run_records[-2]
    if clock_record["record_type"] != "terminal_clock_observed":
        raise ValueError(
            "terminal clock ledger lacks its terminal observation"
        )
    expected_trace_hashes = [
        item["record_sha256"] for item in trace_records
    ]
    expected_estimates = [
        item["payload"]["runtime_record_sha256"]
        for item in trace_records
        if item["record_type"] == "estimate_observed"
    ]
    expected_calls = [
        item["payload"]["runtime_record_sha256"]
        for item in trace_records
        if item["record_type"] == "call_observed"
    ]
    if (
        terminal_payload.get("start_record_sha256")
        != run_records[0]["record_sha256"]
        or terminal_payload.get("trace_record_sha256s")
        != expected_trace_hashes
        or terminal_payload.get("terminal_clock_record_sha256")
        != clock_record["record_sha256"]
        or terminal_payload.get("estimate_sha256s")
        != expected_estimates
        or terminal_payload.get("call_sha256s") != expected_calls
        or clock_record["payload"].get("trace_sequence")
        != len(trace_records)
        or clock_record["payload"].get("elapsed_seconds")
        != event_payload.get("elapsed_seconds")
        or event_payload.get("sequence") != len(trace_records)
    ):
        raise ValueError(
            "terminal clock ledger event does not match its runtime trace"
        )


def _reset_clock_authority_for_tests() -> None:
    """The durable authority has no process-local identity to reset."""


__all__ = [
    "clock_timeline_sha256",
    "terminal_decision_sha256",
    "verify_terminal_event",
]
