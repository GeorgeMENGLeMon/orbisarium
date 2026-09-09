from __future__ import annotations

import re
import unicodedata
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.contracts import digest


_HEX_64 = r"^[a-f0-9]{64}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def normalize_semantic_text(value: str) -> str:
    return re.sub(
        r"\s+",
        " ",
        unicodedata.normalize("NFKC", value).strip(),
    )


def canonical_claim_sha256(
    *,
    proposition: str,
    claim_type: str,
    subject_refs: tuple[str, ...],
    evidence_receipt_sha256s: tuple[str, ...],
) -> str:
    normalized = normalize_semantic_text(proposition)
    if not normalized or not evidence_receipt_sha256s:
        raise ValueError("canonical claim requires proposition and evidence")
    return digest(
        {
            "schema": "paper_atlas_claim.v1",
            "proposition": normalized,
            "claim_type": claim_type,
            "subject_refs": tuple(sorted(set(subject_refs))),
            "evidence_receipt_sha256s": tuple(
                sorted(set(evidence_receipt_sha256s))
            ),
        }
    )


def canonical_contradiction_sha256(
    *,
    proposition: str,
    severity: str,
    evidence_receipt_sha256s: tuple[str, ...],
) -> str:
    normalized = normalize_semantic_text(proposition)
    if len(set(evidence_receipt_sha256s)) < 2:
        raise ValueError("canonical contradiction requires two evidence receipts")
    return digest(
        {
            "schema": "paper_atlas_contradiction.v1",
            "proposition": normalized,
            "severity": severity,
            "evidence_receipt_sha256s": tuple(
                sorted(set(evidence_receipt_sha256s))
            ),
        }
    )


def canonical_gap_sha256(
    *,
    gap_kind: str,
    severity: str,
    subject_refs: tuple[str, ...],
    question: str,
    required_evidence_kind: str,
) -> str:
    return digest(
        {
            "schema": "paper_atlas_gap.v1",
            "gap_kind": gap_kind,
            "severity": severity,
            "subject_refs": tuple(sorted(set(subject_refs))),
            "question": normalize_semantic_text(question),
            "required_evidence_kind": required_evidence_kind.strip(),
        }
    )


class SemanticRoundSnapshot(StrictModel):
    round_no: int = Field(ge=1)
    high_confidence_relation_sha256s: tuple[str, ...]
    novel_claim_sha256s: tuple[str, ...]
    contradiction_sha256s: tuple[str, ...]
    experiment_blueprint_sha256s: tuple[str, ...]
    open_critical_gap_sha256s: tuple[str, ...]
    authority_receipt_sha256s: tuple[str, ...]
    open_high_critical_contradiction_sha256s: tuple[str, ...] = ()
    snapshot_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_snapshot(self) -> Self:
        expected = digest(
            self.model_dump(mode="json", exclude={"snapshot_sha256"})
        )
        if self.snapshot_sha256 != expected:
            raise ValueError("semantic round snapshot hash mismatch")
        return self

    @classmethod
    def create(cls, **values: object) -> SemanticRoundSnapshot:
        payload = dict(values)
        payload.setdefault("open_high_critical_contradiction_sha256s", ())
        for name in (
            "high_confidence_relation_sha256s",
            "novel_claim_sha256s",
            "contradiction_sha256s",
            "experiment_blueprint_sha256s",
            "open_critical_gap_sha256s",
            "authority_receipt_sha256s",
            "open_high_critical_contradiction_sha256s",
        ):
            payload[name] = tuple(
                sorted(set(payload.get(name, ())))  # type: ignore[arg-type]
            )
        payload["snapshot_sha256"] = digest(payload)
        return cls.model_validate(payload)


class SemanticRoundDelta(StrictModel):
    added_relation_sha256s: tuple[str, ...]
    added_claim_sha256s: tuple[str, ...]
    added_contradiction_sha256s: tuple[str, ...]
    changed_experiment_sha256s: tuple[str, ...]
    resolved_critical_gap_sha256s: tuple[str, ...]
    gain_count: int = Field(ge=0)
    delta_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_delta(self) -> Self:
        expected_gain = sum(
            len(items)
            for items in (
                self.added_relation_sha256s,
                self.added_claim_sha256s,
                self.added_contradiction_sha256s,
                self.changed_experiment_sha256s,
            )
        )
        if self.gain_count != expected_gain:
            raise ValueError("semantic round gain count mismatch")
        expected = digest(
            self.model_dump(mode="json", exclude={"delta_sha256"})
        )
        if self.delta_sha256 != expected:
            raise ValueError("semantic round delta hash mismatch")
        return self


class ConvergenceState(StrictModel):
    snapshots: tuple[SemanticRoundSnapshot, ...]
    deltas: tuple[SemanticRoundDelta, ...]
    zero_gain_rounds: int = Field(ge=0)

    @classmethod
    def empty(cls) -> ConvergenceState:
        return cls(snapshots=(), deltas=(), zero_gain_rounds=0)


def semantic_delta(
    before: SemanticRoundSnapshot | None,
    after: SemanticRoundSnapshot,
) -> SemanticRoundDelta:
    def values(
        snapshot: SemanticRoundSnapshot | None,
        name: str,
    ) -> set[str]:
        return set(getattr(snapshot, name, ())) if snapshot is not None else set()

    added_relations = tuple(
        sorted(
            set(after.high_confidence_relation_sha256s)
            - values(before, "high_confidence_relation_sha256s")
        )
    )
    added_claims = tuple(
        sorted(
            set(after.novel_claim_sha256s)
            - values(before, "novel_claim_sha256s")
        )
    )
    added_contradictions = tuple(
        sorted(
            set(after.contradiction_sha256s)
            - values(before, "contradiction_sha256s")
        )
    )
    changed_experiments = tuple(
        sorted(
            set(after.experiment_blueprint_sha256s)
            - values(before, "experiment_blueprint_sha256s")
        )
    )
    resolved = tuple(
        sorted(
            values(before, "open_critical_gap_sha256s")
            - set(after.open_critical_gap_sha256s)
        )
    )
    payload = {
        "added_relation_sha256s": added_relations,
        "added_claim_sha256s": added_claims,
        "added_contradiction_sha256s": added_contradictions,
        "changed_experiment_sha256s": changed_experiments,
        "resolved_critical_gap_sha256s": resolved,
        "gain_count": sum(
            len(item)
            for item in (
                added_relations,
                added_claims,
                added_contradictions,
                changed_experiments,
            )
        ),
    }
    return SemanticRoundDelta(**payload, delta_sha256=digest(payload))


def record_round(
    state: ConvergenceState,
    snapshot: SemanticRoundSnapshot,
) -> ConvergenceState:
    canonical = SemanticRoundSnapshot.create(
        **snapshot.model_dump(mode="python", exclude={"snapshot_sha256"})
    )
    if state.snapshots and canonical.round_no <= state.snapshots[-1].round_no:
        raise ValueError("semantic round numbers must increase")
    delta = semantic_delta(
        state.snapshots[-1] if state.snapshots else None,
        canonical,
    )
    zero = state.zero_gain_rounds + 1 if delta.gain_count == 0 else 0
    return ConvergenceState(
        snapshots=(*state.snapshots, canonical),
        deltas=(*state.deltas, delta),
        zero_gain_rounds=zero,
    )


def has_converged(
    state: ConvergenceState,
    *,
    required_zero_gain_rounds: int = 2,
) -> bool:
    if not state.snapshots:
        return False
    latest = state.snapshots[-1]
    return (
        state.zero_gain_rounds >= required_zero_gain_rounds
        and not latest.open_critical_gap_sha256s
        and not latest.open_high_critical_contradiction_sha256s
    )


__all__ = [
    "ConvergenceState",
    "SemanticRoundDelta",
    "SemanticRoundSnapshot",
    "canonical_claim_sha256",
    "canonical_contradiction_sha256",
    "canonical_gap_sha256",
    "has_converged",
    "normalize_semantic_text",
    "record_round",
    "semantic_delta",
]
