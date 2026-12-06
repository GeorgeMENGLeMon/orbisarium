from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from getinfo.microkernel.models import (
    InterruptState,
    PriorityVector,
    ResearchInterrupt,
    freeze_json,
    to_plain_json,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.utils import utc_now


DossierResolver = Callable[[dict[str, Any]], str | None]


def _evidence_ids(payload: Mapping[str, Any]) -> tuple[str, ...]:
    value = payload.get("evidence_ids", ())
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError("payload.evidence_ids must be a sequence of strings")
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError("payload.evidence_ids must contain nonempty strings")
    return tuple(sorted(set(value)))


def canonical_interrupt_dedupe_key(
    *,
    interrupt_type: str,
    source_ref: str,
    dossier_id: str | None,
    evidence_ids: Sequence[str],
) -> str:
    canonical = json.dumps(
        [
            interrupt_type,
            source_ref,
            dossier_id or "",
            sorted(set(evidence_ids)),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InterruptCandidate:
    interrupt_type: str
    source_ref: str
    priority: PriorityVector
    payload: Mapping[str, Any] = field(default_factory=dict)
    dossier_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.interrupt_type, str) or not self.interrupt_type.strip():
            raise ValueError("interrupt_type must be a nonempty string")
        if not isinstance(self.source_ref, str) or not self.source_ref.strip():
            raise ValueError("source_ref must be a nonempty string")
        if not isinstance(self.priority, PriorityVector):
            raise TypeError("priority must be PriorityVector")
        if self.dossier_id is not None and (
            not isinstance(self.dossier_id, str) or not self.dossier_id.strip()
        ):
            raise ValueError("dossier_id must be a nonempty string when provided")
        frozen = freeze_json(self.payload)
        if not isinstance(frozen, Mapping):
            raise TypeError("payload must be a JSON object")
        _evidence_ids(frozen)
        object.__setattr__(self, "payload", frozen)


@dataclass(frozen=True)
class InterruptRoutingResult:
    interrupt: ResearchInterrupt
    resolution: Literal["provided", "resolved", "unresolved"]
    coalesced: bool


class InterruptRouter:
    def __init__(
        self,
        repository: SQLMicrokernelRepository,
        *,
        resolve_dossier: DossierResolver | None = None,
        now: Callable[[], str] = utc_now,
    ) -> None:
        self.repository = repository
        self.resolve_dossier = resolve_dossier or (lambda _payload: None)
        self.now = now

    def route(self, candidate: InterruptCandidate) -> InterruptRoutingResult:
        plain_payload = to_plain_json(candidate.payload)
        if not isinstance(plain_payload, dict):
            raise TypeError("candidate payload must decode to a JSON object")

        dossier_id = candidate.dossier_id
        resolution: Literal["provided", "resolved", "unresolved"] = "provided"
        if dossier_id is None:
            dossier_id = self.resolve_dossier(plain_payload)
            resolution = "resolved" if dossier_id else "unresolved"
        if dossier_id is not None and (
            not isinstance(dossier_id, str) or not dossier_id.strip()
        ):
            raise ValueError("dossier resolver must return a nonempty string or None")

        evidence_ids = _evidence_ids(candidate.payload)
        plain_payload["evidence_ids"] = list(evidence_ids)
        dedupe_key = canonical_interrupt_dedupe_key(
            interrupt_type=candidate.interrupt_type,
            source_ref=candidate.source_ref,
            dossier_id=dossier_id,
            evidence_ids=evidence_ids,
        )
        timestamp = self.now()
        stored = self.repository.upsert_interrupt(
            ResearchInterrupt(
                id=f"interrupt_{dedupe_key[:32]}",
                dedupe_key=dedupe_key,
                dossier_id=dossier_id,
                interrupt_type=candidate.interrupt_type,
                source_ref=candidate.source_ref,
                state=(
                    InterruptState.QUEUED
                    if dossier_id is not None
                    else InterruptState.CANDIDATE
                ),
                priority=candidate.priority,
                payload=plain_payload,
                first_seen_at=timestamp,
                last_seen_at=timestamp,
            )
        )
        return InterruptRoutingResult(
            interrupt=stored,
            resolution=resolution,
            coalesced=stored.occurrence_count > 1,
        )


__all__ = [
    "InterruptCandidate",
    "InterruptRouter",
    "InterruptRoutingResult",
    "canonical_interrupt_dedupe_key",
]
