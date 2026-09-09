from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Iterator

from filelock import FileLock
from pydantic import BaseModel, ConfigDict

from getinfo.paper_atlas.build_state import (
    EVENT_ADAPTER,
    Event,
    PaperAtlasBuildState,
    reduce_build_event,
)
from getinfo.paper_atlas.model_execution import (
    GatewayAttemptCapture,
    ModelAttemptRecord,
)
from getinfo.paper_atlas.projection_records import AcceptedOperation


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class LegacyTask4Diagnostic(StrictModel):
    schema_version: int
    status: str
    resumable: bool = False
    source_path: str


def _canonical_json(value: object) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _hmac(key: bytes, value: object) -> str:
    return hmac.new(
        key,
        _canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f"{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        handle.write(_canonical_json(value))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


class PaperAtlasBuildStore:
    def __init__(
        self,
        state_dir: str | Path,
        *,
        integrity_key: bytes,
    ) -> None:
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError("build store integrity key must be at least 32 bytes")
        self.state_dir = Path(state_dir)
        self.integrity_key = integrity_key
        (self.state_dir / "builds").mkdir(parents=True, exist_ok=True)

    def build_dir(self, build_id: str) -> Path:
        if not build_id.strip() or "/" in build_id or build_id in {".", ".."}:
            raise ValueError("invalid build id")
        return self.state_dir / "builds" / build_id

    def lock(self, build_id: str) -> FileLock:
        path = self.build_dir(build_id)
        path.mkdir(parents=True, exist_ok=True)
        return FileLock(str(path / "build.lock"))

    @staticmethod
    def _events_path(build_dir: Path) -> Path:
        return build_dir / "events.jsonl"

    @staticmethod
    def _checkpoint_path(build_dir: Path) -> Path:
        return build_dir / "checkpoint.json"

    def initialize(self, state: PaperAtlasBuildState) -> PaperAtlasBuildState:
        build_dir = self.build_dir(state.build_id)
        build_dir.mkdir(parents=True, exist_ok=True)
        with self.lock(state.build_id):
            if self._events_path(build_dir).exists():
                existing = self._load_state_unlocked(build_dir)
                if existing != state:
                    raise ValueError("build identity already has different state")
                return existing
            payload = {
                "sequence_no": 1,
                "previous_event_hmac_sha256": "",
                "record_type": "initial_state",
                "state": state.model_dump(mode="json"),
            }
            self._append_record(build_dir, payload)
            self._write_checkpoint(build_dir, state)
        return state

    def _append_record(
        self,
        build_dir: Path,
        payload: Mapping[str, object],
    ) -> str:
        record = dict(payload)
        record["record_hmac_sha256"] = _hmac(self.integrity_key, record)
        path = self._events_path(build_dir)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical_json(record))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        return str(record["record_hmac_sha256"])

    def _read_records(self, build_dir: Path) -> tuple[dict[str, Any], ...]:
        path = self._events_path(build_dir)
        if not path.exists():
            raise FileNotFoundError(path)
        records: list[dict[str, Any]] = []
        for number, line in enumerate(
            (
                item
                for item in path.read_text(encoding="utf-8").split("\n")
                if item.strip()
            ),
            start=1,
        ):
            record = json.loads(line)
            supplied = str(record.pop("record_hmac_sha256", ""))
            previous = (
                records[-1]["record_hmac_sha256"] if records else ""
            )
            if (
                record.get("sequence_no") != number
                or record.get("previous_event_hmac_sha256") != previous
                or not hmac.compare_digest(
                    supplied, _hmac(self.integrity_key, record)
                )
            ):
                raise ValueError("Paper Atlas build journal HMAC mismatch")
            record["record_hmac_sha256"] = supplied
            records.append(record)
        if not records:
            raise ValueError("Paper Atlas build journal is empty")
        return tuple(records)

    def _write_checkpoint(
        self,
        build_dir: Path,
        state: PaperAtlasBuildState,
    ) -> None:
        payload = {
            "state": state.model_dump(mode="json"),
            "journal_tail_hmac_sha256": self._read_records(build_dir)[-1][
                "record_hmac_sha256"
            ],
        }
        _atomic_json(
            self._checkpoint_path(build_dir),
            {
                **payload,
                "checkpoint_hmac_sha256": _hmac(self.integrity_key, payload),
            },
        )

    def _load_state_unlocked(
        self,
        build_dir: Path,
    ) -> PaperAtlasBuildState:
        records = self._read_records(build_dir)
        initial = records[0]
        if initial.get("record_type") != "initial_state":
            raise ValueError("Paper Atlas build journal lacks initial state")
        state = PaperAtlasBuildState.model_validate(initial.get("state"))
        for record in records[1:]:
            if record.get("record_type") != "event":
                raise ValueError("Paper Atlas build journal record is invalid")
            event = EVENT_ADAPTER.validate_python(record.get("event"))
            state = reduce_build_event(state, event)
        checkpoint_path = self._checkpoint_path(build_dir)
        if checkpoint_path.exists():
            checkpoint = json.loads(
                checkpoint_path.read_text(encoding="utf-8")
            )
            supplied = str(checkpoint.pop("checkpoint_hmac_sha256", ""))
            if not hmac.compare_digest(
                supplied, _hmac(self.integrity_key, checkpoint)
            ):
                raise ValueError("Paper Atlas checkpoint HMAC mismatch")
            cached = PaperAtlasBuildState.model_validate(checkpoint["state"])
            if (
                cached != state
                or checkpoint.get("journal_tail_hmac_sha256")
                != records[-1]["record_hmac_sha256"]
            ):
                self._write_checkpoint(build_dir, state)
        else:
            self._write_checkpoint(build_dir, state)
        return state

    def load_state(self, build_id: str) -> PaperAtlasBuildState:
        with self.lock(build_id):
            return self._load_state_unlocked(self.build_dir(build_id))

    def append_event(
        self,
        build_id: str,
        event: Event,
        *,
        expected_revision: int,
    ) -> PaperAtlasBuildState:
        build_dir = self.build_dir(build_id)
        with self.lock(build_id):
            state = self._load_state_unlocked(build_dir)
            if state.revision != expected_revision:
                raise ValueError("stale Paper Atlas build revision")
            updated = reduce_build_event(state, event)
            records = self._read_records(build_dir)
            payload = {
                "sequence_no": len(records) + 1,
                "previous_event_hmac_sha256": records[-1][
                    "record_hmac_sha256"
                ],
                "record_type": "event",
                "event": event.model_dump(mode="json"),
            }
            self._append_record(build_dir, payload)
            self._write_checkpoint(build_dir, updated)
            return updated

    def _write_signed_artifact(
        self,
        path: Path,
        *,
        kind: str,
        payload: object,
    ) -> str:
        plain = (
            payload.model_dump(mode="json")
            if isinstance(payload, BaseModel)
            else payload
        )
        envelope = {"kind": kind, "payload": plain}
        signature = _hmac(self.integrity_key, envelope)
        _atomic_json(path, {**envelope, "hmac_sha256": signature})
        return hashlib.sha256(
            _canonical_json(envelope).encode("utf-8")
        ).hexdigest()

    def _read_signed_artifact(
        self,
        path: Path,
        *,
        kind: str,
    ) -> object:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        supplied = str(envelope.pop("hmac_sha256", ""))
        if (
            envelope.get("kind") != kind
            or not hmac.compare_digest(
                supplied, _hmac(self.integrity_key, envelope)
            )
        ):
            raise ValueError(f"Paper Atlas {kind} HMAC mismatch")
        return envelope.get("payload")

    def persist_gateway_capture(
        self,
        build_id: str,
        capture: GatewayAttemptCapture,
    ) -> str:
        path = (
            self.build_dir(build_id)
            / "attempts"
            / f"{capture.attempt_id}.capture.json"
        )
        if path.exists():
            existing = GatewayAttemptCapture.model_validate(
                self._read_signed_artifact(path, kind="gateway_attempt_capture")
            )
            if existing != capture:
                raise ValueError("gateway attempt capture identity collision")
            return existing.capture_sha256
        return self._write_signed_artifact(
            path, kind="gateway_attempt_capture", payload=capture
        )

    def persist_attempt(
        self,
        build_id: str,
        attempt: ModelAttemptRecord,
    ) -> str:
        root = self.build_dir(build_id)
        path = root / "attempts" / f"{attempt.attempt_id}.json"
        if path.exists():
            existing = self.load_attempt(build_id, attempt.attempt_id)
            if existing != attempt:
                raise ValueError("model attempt identity collision")
            return existing.record_sha256
        self._write_signed_artifact(
            root / "replay" / "requests" / f"{attempt.attempt_id}.json",
            kind="request_replay_manifest",
            payload=attempt.request,
        )
        self._write_signed_artifact(
            root / "replay" / "responses" / f"{attempt.attempt_id}.json",
            kind="response_replay_manifest",
            payload=attempt.response,
        )
        self._write_signed_artifact(
            path, kind="model_attempt_record", payload=attempt
        )
        return attempt.record_sha256

    def load_attempt(
        self,
        build_id: str,
        attempt_id: str,
    ) -> ModelAttemptRecord:
        payload = self._read_signed_artifact(
            self.build_dir(build_id) / "attempts" / f"{attempt_id}.json",
            kind="model_attempt_record",
        )
        return ModelAttemptRecord.model_validate(payload)

    def load_attempts(
        self,
        build_id: str,
    ) -> tuple[ModelAttemptRecord, ...]:
        root = self.build_dir(build_id) / "attempts"
        if not root.exists():
            return ()
        return tuple(
            self.load_attempt(build_id, path.stem)
            for path in sorted(root.glob("*.json"))
            if not path.name.endswith(".capture.json")
        )

    def persist_operation(
        self,
        build_id: str,
        operation: AcceptedOperation,
    ) -> str:
        filename = hashlib.sha256(
            operation.operation_key.encode("utf-8")
        ).hexdigest()
        path = (
            self.build_dir(build_id)
            / "accepted-operations"
            / f"{filename}.json"
        )
        if path.exists():
            existing = AcceptedOperation.model_validate(
                self._read_signed_artifact(
                    path, kind="accepted_operation"
                )
            )
            if existing != operation:
                raise ValueError("accepted operation identity collision")
            return hashlib.sha256(
                _canonical_json(
                    {
                        "kind": "accepted_operation",
                        "payload": existing.model_dump(mode="json"),
                    }
                ).encode("utf-8")
            ).hexdigest()
        return self._write_signed_artifact(
            path,
            kind="accepted_operation",
            payload=operation,
        )

    def load_operations(
        self,
        build_id: str,
    ) -> tuple[AcceptedOperation, ...]:
        root = self.build_dir(build_id) / "accepted-operations"
        if not root.exists():
            return ()
        return tuple(
            AcceptedOperation.model_validate(
                self._read_signed_artifact(
                    path, kind="accepted_operation"
                )
            )
            for path in sorted(root.glob("*.json"))
        )

    def persist_import(self, build_id: str, import_plan: BaseModel) -> str:
        from getinfo.paper_atlas.investigation_outbox import (
            InvestigationImportPlan,
        )

        candidate = InvestigationImportPlan.model_validate(import_plan)
        import_id = str(getattr(import_plan, "import_id"))
        path = (
            self.build_dir(build_id)
            / "investigation-imports"
            / f"{import_id}.json"
        )
        if path.exists():
            existing = InvestigationImportPlan.model_validate(
                self._read_signed_artifact(
                    path, kind="investigation_import"
                )
            )
            immutable = {
                "status",
                "applied_sequences",
                "after_frontier",
                "plan_sha256",
            }
            if (
                existing.model_dump(exclude=immutable)
                != candidate.model_dump(exclude=immutable)
                or existing.status == "applied"
                and existing != candidate
            ):
                raise ValueError("investigation import identity collision")
            if existing == candidate:
                return existing.plan_sha256
        self._write_signed_artifact(
            path,
            kind="investigation_import",
            payload=candidate,
        )
        return candidate.plan_sha256

    def load_imports(
        self,
        build_id: str,
        *,
        model: type[BaseModel],
    ) -> tuple[BaseModel, ...]:
        root = self.build_dir(build_id) / "investigation-imports"
        if not root.exists():
            return ()
        return tuple(
            model.model_validate(
                self._read_signed_artifact(
                    path, kind="investigation_import"
                )
            )
            for path in sorted(root.glob("*.json"))
        )

    def persist_artifact_intent(
        self,
        build_id: str,
        payload: Mapping[str, object],
    ) -> str:
        return self._write_signed_artifact(
            self.build_dir(build_id) / "artifact-intent.json",
            kind="artifact_persist_intent",
            payload=dict(payload),
        )

    def persist_final_receipt(
        self,
        build_id: str,
        receipt: BaseModel,
    ) -> str:
        return self._write_signed_artifact(
            self.build_dir(build_id) / "final-receipt.json",
            kind="paper_atlas_final_receipt",
            payload=receipt,
        )

    def load_final_receipt(
        self,
        build_id: str,
        *,
        model: type[BaseModel],
    ) -> BaseModel | None:
        path = self.build_dir(build_id) / "final-receipt.json"
        if not path.exists():
            return None
        return model.model_validate(
            self._read_signed_artifact(
                path, kind="paper_atlas_final_receipt"
            )
        )

    def read_legacy_diagnostic(
        self,
        path: str | Path,
    ) -> LegacyTask4Diagnostic:
        source = Path(path)
        raw = json.loads(source.read_text(encoding="utf-8"))
        state = raw.get("state")
        if not isinstance(state, dict) or state.get("schema_version") != 1:
            raise ValueError("not a legacy Task 4 state")
        return LegacyTask4Diagnostic(
            schema_version=1,
            status=str(state.get("status") or "unknown"),
            resumable=False,
            source_path=str(source),
        )


__all__ = [
    "LegacyTask4Diagnostic",
    "PaperAtlasBuildStore",
]
