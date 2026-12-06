from __future__ import annotations

import json
import os
import tempfile
import hashlib
from dataclasses import asdict
from pathlib import Path

from filelock import FileLock

from getinfo.harness.context import ContextAllocator
from getinfo.harness.contracts import (
    BlackboardSnapshot,
    ContextBudget,
    ContextEnvelope,
    Observation,
    TaskNode,
)


class ResearchBlackboard:
    """Durable, append-only dossier state with content-free operational receipts."""

    def __init__(self, state_dir: str | Path) -> None:
        self.state_dir = Path(state_dir)
        self.events_path = self.state_dir / "blackboard.jsonl"
        self.metadata_path = self.state_dir / "blackboard-meta.json"
        self.audit_path = self.state_dir / "blackboard.log.jsonl"
        self._lock = FileLock(str(self.state_dir / "blackboard.lock"))
        self._allocator = ContextAllocator()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._reconcile_metadata_unlocked()

    def append_observation(self, observation: Observation) -> int:
        with self._lock:
            events = self._read_events_unlocked()
            if any(
                event["observation"]["dossier_id"] == observation.dossier_id
                and event["observation"]["observation_id"] == observation.observation_id
                for event in events
            ):
                raise ValueError("blackboard is append-only; observation already exists")
            return self._append_observation_unlocked(events, observation)

    def ensure_observation(self, observation: Observation) -> int:
        """Append once, or reuse an identical durable observation during resume."""

        with self._lock:
            events = self._read_events_unlocked()
            for event in events:
                raw = event["observation"]
                if (
                    raw["dossier_id"] != observation.dossier_id
                    or raw["observation_id"] != observation.observation_id
                ):
                    continue
                existing = Observation(**raw)
                if existing != observation:
                    raise ValueError("blackboard observation identity collision")
                return int(event["sequence_no"])
            return self._append_observation_unlocked(events, observation)

    def _append_observation_unlocked(
        self,
        events: list[dict[str, object]],
        observation: Observation,
    ) -> int:
        sequence_no = len(events) + 1
        previous_hash = str(events[-1]["event_sha256"]) if events else ""
        event = {
            "sequence_no": sequence_no,
            "previous_event_sha256": previous_hash,
            "observation": asdict(observation),
        }
        event["event_sha256"] = self._event_sha256(event)
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._write_metadata_unlocked(events + [event])
        self._append_audit_unlocked(
            {"event": "observation_appended", "sequence_no": sequence_no, "dossier_id": observation.dossier_id}
        )
        return sequence_no

    def snapshot(self, dossier_id: str, sequence_no: int | None = None) -> BlackboardSnapshot:
        if not dossier_id.strip():
            raise ValueError("dossier_id is required")
        with self._lock:
            events = self._read_events_unlocked()
        maximum = len(events) if sequence_no is None else sequence_no
        if maximum < 0 or maximum > len(events):
            raise ValueError("sequence_no is outside blackboard history")
        observations = tuple(
            Observation(**event["observation"])
            for event in events
            if event["sequence_no"] <= maximum and event["observation"]["dossier_id"] == dossier_id
        )
        return BlackboardSnapshot(dossier_id=dossier_id, sequence_no=maximum, observations=observations)

    def allocate(
        self,
        task: TaskNode,
        budget: ContextBudget,
        *,
        sequence_no: int | None = None,
    ) -> ContextEnvelope:
        snapshot = self.snapshot(task.dossier_id, sequence_no=sequence_no)
        if not snapshot.observations:
            with self._lock:
                has_observations = bool(self._read_events_unlocked())
            if has_observations:
                raise ValueError("task dossier_id has no blackboard observations")
        return self._allocator.allocate(
            task=task,
            observations=snapshot.observations,
            budget=budget,
            sequence_no=snapshot.sequence_no,
        )

    def _read_events_unlocked(self) -> list[dict[str, object]]:
        if not self.events_path.exists():
            return []
        events: list[dict[str, object]] = []
        for expected, line in enumerate(
            (
                line
                for line in self.events_path.read_text(encoding="utf-8").split("\n")
                if line.strip()
            ),
            start=1,
        ):
            try:
                event = json.loads(line)
                if not isinstance(event, dict) or event.get("sequence_no") != expected:
                    raise ValueError
                previous_hash = str(events[-1]["event_sha256"]) if events else ""
                if event.get("previous_event_sha256") != previous_hash:
                    raise ValueError("blackboard hash chain previous hash mismatch")
                if event.get("event_sha256") != self._event_sha256(event):
                    raise ValueError("blackboard hash chain content mismatch")
                observation = event.get("observation")
                if not isinstance(observation, dict):
                    raise ValueError
                Observation(**observation)
            except ValueError as exc:
                if str(exc).startswith("blackboard hash chain"):
                    raise
                raise ValueError("invalid blackboard event history") from exc
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("invalid blackboard event history") from exc
            events.append(event)
        return events

    def _event_sha256(self, event: dict[str, object]) -> str:
        payload = {
            "sequence_no": event.get("sequence_no"),
            "previous_event_sha256": event.get("previous_event_sha256"),
            "observation": event.get("observation"),
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _reconcile_metadata_unlocked(self) -> None:
        events = self._read_events_unlocked()
        expected = self._metadata(events)
        try:
            current = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            current = None
        if current is None or (isinstance(current, dict) and current.get("schema_version") == 1):
            self._write_metadata_unlocked(events)
            return
        if not isinstance(current, dict):
            raise ValueError("invalid blackboard metadata")
        if current == expected:
            return
        stored_sequence_no = current.get("last_sequence_no")
        stored_hash = current.get("last_event_sha256")
        if (
            isinstance(stored_sequence_no, int)
            and 0 <= stored_sequence_no <= len(events)
            and isinstance(stored_hash, str)
            and (stored_sequence_no == 0 or events[stored_sequence_no - 1]["event_sha256"] == stored_hash)
        ):
            self._write_metadata_unlocked(events)
            return
        raise ValueError("blackboard metadata hash anchor does not match event history")

    def _metadata(self, events: list[dict[str, object]]) -> dict[str, object]:
        dossiers: dict[str, int] = {}
        for event in events:
            observation = event["observation"]
            assert isinstance(observation, dict)
            dossiers[str(observation["dossier_id"])] = int(event["sequence_no"])
        return {
            "schema_version": 2,
            "last_sequence_no": len(events),
            "last_event_sha256": str(events[-1]["event_sha256"]) if events else "",
            "dossiers": dossiers,
        }

    def _write_metadata_unlocked(self, events: list[dict[str, object]]) -> None:
        payload = self._metadata(events)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.state_dir, prefix="blackboard-meta.", suffix=".tmp", delete=False
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            temp_path = Path(handle.name)
        os.replace(temp_path, self.metadata_path)

    def _append_audit_unlocked(self, payload: dict[str, object]) -> None:
        with self.audit_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            handle.write("\n")
