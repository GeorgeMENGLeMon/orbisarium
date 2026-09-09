from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import Observation
from getinfo.paper_atlas.build_state import BlackboardFrontier
from getinfo.paper_atlas.contracts import digest


_HEX_64 = r"^[a-f0-9]{64}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


def _observation_payload(observation: Observation) -> dict[str, object]:
    return {
        "dossier_id": observation.dossier_id,
        "observation_id": observation.observation_id,
        "evidence_ids": observation.evidence_ids,
        "chunk_id": observation.chunk_id,
        "text": observation.text,
        "source_ref": observation.source_ref,
        "observation_type": observation.observation_type,
    }


class AuthoritativeObservation(StrictModel):
    observation: Observation
    evidence_receipt_sha256s: tuple[str, ...] = Field(min_length=1)
    source_content_sha256: str = Field(pattern=_HEX_64)
    canonical_source_identity_sha256: str = Field(pattern=_HEX_64)
    observation_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_observation(self) -> Self:
        if not self.observation.evidence_ids:
            raise ValueError("authoritative observation requires evidence")
        if len(self.evidence_receipt_sha256s) != len(
            self.observation.evidence_ids
        ):
            raise ValueError("every observation evidence ID requires a receipt")
        expected = digest(
            {
                "observation": _observation_payload(self.observation),
                "evidence_receipt_sha256s": (
                    self.evidence_receipt_sha256s
                ),
                "source_content_sha256": self.source_content_sha256,
                "canonical_source_identity_sha256": (
                    self.canonical_source_identity_sha256
                ),
            }
        )
        if self.observation_sha256 != expected:
            raise ValueError("authoritative observation hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        observation: Observation,
        evidence_receipt_sha256s: tuple[str, ...],
        source_content_sha256: str,
        canonical_source_identity_sha256: str,
    ) -> AuthoritativeObservation:
        payload = {
            "observation": observation,
            "evidence_receipt_sha256s": tuple(evidence_receipt_sha256s),
            "source_content_sha256": source_content_sha256,
            "canonical_source_identity_sha256": (
                canonical_source_identity_sha256
            ),
        }
        return cls(**payload, observation_sha256=digest(payload))


class InvestigationImportPlan(StrictModel):
    import_id: str = Field(min_length=1)
    build_id: str = Field(min_length=1)
    operation_key: str = Field(min_length=1)
    request_sha256: str = Field(pattern=_HEX_64)
    investigation_receipt_sha256: str = Field(pattern=_HEX_64)
    before_frontier: BlackboardFrontier
    observations: tuple[AuthoritativeObservation, ...]
    resolved_gap_sha256s: tuple[str, ...]
    status: Literal["prepared", "applied"]
    applied_sequences: tuple[int, ...] = ()
    after_frontier: BlackboardFrontier | None = None
    plan_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_plan(self) -> Self:
        expected = digest(
            self.model_dump(mode="json", exclude={"plan_sha256"})
        )
        if self.plan_sha256 != expected:
            raise ValueError("investigation import plan hash mismatch")
        if self.status == "prepared" and (
            self.applied_sequences or self.after_frontier is not None
        ):
            raise ValueError("prepared import cannot contain applied state")
        if self.status == "applied" and (
            len(self.applied_sequences) != len(self.observations)
            or self.after_frontier is None
        ):
            raise ValueError("applied import requires exact sequences and frontier")
        return self

    @classmethod
    def create(cls, **values: object) -> InvestigationImportPlan:
        payload = dict(values)
        payload["plan_sha256"] = digest(payload)
        return cls.model_validate(payload)


class ExternalFrontierInterleave(RuntimeError):
    pass


def frontier_for(
    board: ResearchBlackboard,
    dossier_id: str,
) -> BlackboardFrontier:
    snapshot = board.snapshot(dossier_id)
    return BlackboardFrontier(
        sequence_no=snapshot.sequence_no,
        snapshot_sha256=digest(
            {
                "dossier_id": snapshot.dossier_id,
                "sequence_no": snapshot.sequence_no,
                "observations": snapshot.observations,
            }
        ),
    )


def prepare_import_plan(
    *,
    build_id: str,
    operation_key: str,
    request_sha256: str,
    investigation_receipt_sha256: str,
    before_frontier: BlackboardFrontier,
    observations: tuple[AuthoritativeObservation, ...],
    expected_new_evidence_ids: tuple[str, ...],
    resolved_gap_sha256s: tuple[str, ...],
) -> InvestigationImportPlan:
    ordered = tuple(
        sorted(observations, key=lambda item: item.observation_sha256)
    )
    observed_ids = tuple(
        sorted(
            {
                evidence_id
                for item in ordered
                for evidence_id in item.observation.evidence_ids
            }
        )
    )
    expected = tuple(sorted(set(expected_new_evidence_ids)))
    if observed_ids != expected:
        raise ValueError("investigation evidence set does not match observations")
    identities: dict[str, str] = {}
    for item in ordered:
        for evidence_id in item.observation.evidence_ids:
            prior = identities.setdefault(
                evidence_id, item.observation_sha256
            )
            if prior != item.observation_sha256:
                raise ValueError(
                    "one evidence ID maps to multiple observations"
                )
    payload = {
        "import_id": "paper-atlas-import-"
        + digest(
            {
                "build_id": build_id,
                "operation_key": operation_key,
                "request_sha256": request_sha256,
                "investigation_receipt_sha256": (
                    investigation_receipt_sha256
                ),
                "observations": ordered,
            }
        )[:24],
        "build_id": build_id,
        "operation_key": operation_key,
        "request_sha256": request_sha256,
        "investigation_receipt_sha256": investigation_receipt_sha256,
        "before_frontier": before_frontier,
        "observations": ordered,
        "resolved_gap_sha256s": tuple(
            sorted(set(resolved_gap_sha256s))
        ),
        "status": "prepared",
        "applied_sequences": (),
        "after_frontier": None,
    }
    return InvestigationImportPlan.create(**payload)


def apply_import_plan(
    plan: InvestigationImportPlan,
    *,
    board: ResearchBlackboard,
    dossier_id: str,
    crash_hook: Callable[[str, str], None] | None = None,
) -> InvestigationImportPlan:
    current = frontier_for(board, dossier_id)
    maximum_expected = (
        plan.before_frontier.sequence_no + len(plan.observations)
    )
    if current == plan.before_frontier:
        pass
    elif (
        plan.after_frontier is not None
        and current == plan.after_frontier
        and plan.status == "applied"
    ):
        pass
    elif not (
        plan.before_frontier.sequence_no
        < current.sequence_no
        <= maximum_expected
    ):
        raise ExternalFrontierInterleave(
            "blackboard frontier changed outside the import outbox"
        )
    if crash_hook is not None:
        crash_hook("before_first_append", plan.import_id)
    sequences: list[int] = []
    for index, authoritative in enumerate(plan.observations):
        observation = authoritative.observation
        if observation.dossier_id != dossier_id:
            raise ValueError("investigation observation belongs to another dossier")
        sequence = board.ensure_observation(observation)
        expected_sequence = plan.before_frontier.sequence_no + index + 1
        if sequence != expected_sequence:
            raise ExternalFrontierInterleave(
                "blackboard import was interleaved with external evidence"
            )
        sequences.append(sequence)
        if crash_hook is not None:
            crash_hook(f"after_append:{index}", plan.import_id)
    after = frontier_for(board, dossier_id)
    if after.sequence_no != maximum_expected:
        raise ExternalFrontierInterleave(
            "blackboard import frontier contains external evidence"
        )
    if crash_hook is not None:
        crash_hook("before_import_applied", plan.import_id)
    payload = plan.model_dump(
        mode="python",
        exclude={"plan_sha256"},
    )
    payload.update(
        {
            "status": "applied",
            "applied_sequences": tuple(sequences),
            "after_frontier": after,
        }
    )
    return InvestigationImportPlan.create(**payload)


__all__ = [
    "AuthoritativeObservation",
    "ExternalFrontierInterleave",
    "InvestigationImportPlan",
    "apply_import_plan",
    "frontier_for",
    "prepare_import_plan",
]
