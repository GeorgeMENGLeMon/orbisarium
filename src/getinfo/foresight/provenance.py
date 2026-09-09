from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Mapping

from getinfo.dossiers.models import DossierSnapshot
from getinfo.dossiers.repository import DossierRepository
from getinfo.dossiers.source_identity import CanonicalSourceIdentity
from getinfo.foresight.convergence import ConvergenceBranch
from getinfo.foresight.orchestration_types import ForesightOrchestrationRequest
from getinfo.foresight.trajectories import CoverageReceipt, TrajectoryObservation


@dataclass(frozen=True)
class ProvenanceFailure:
    status: str
    blocker: str


@dataclass(frozen=True)
class CanonicalizedProvenance:
    observations: tuple[TrajectoryObservation, ...]
    branches: tuple[ConvergenceBranch, ...]
    coverage: CoverageReceipt
    identities: tuple[CanonicalSourceIdentity, ...]


def _snapshot_evidence(snapshot: DossierSnapshot) -> dict[str, Mapping[str, object]]:
    raw = snapshot.snapshot.get("evidence")
    if not isinstance(raw, list):
        return {}
    return {
        str(item.get("evidence_id") or ""): item
        for item in raw
        if isinstance(item, Mapping) and str(item.get("evidence_id") or "").strip()
    }


def _frozen_identity(item: Mapping[str, object]) -> Mapping[str, object] | None:
    raw = item.get("raw")
    if not isinstance(raw, Mapping):
        return None
    source = raw.get("snapshot_source")
    if not isinstance(source, Mapping):
        return None
    identity = source.get("canonical_identity")
    return identity if isinstance(identity, Mapping) else None


class CanonicalProvenanceResolver:
    """Replace caller identity claims with snapshot-bound source-universe truth."""

    def __init__(self, repository: DossierRepository) -> None:
        self.repository = repository

    def identities(
        self,
        snapshot: DossierSnapshot,
        evidence_ids: tuple[str, ...],
    ) -> tuple[dict[str, CanonicalSourceIdentity] | None, ProvenanceFailure | None]:
        frozen_evidence = _snapshot_evidence(snapshot)
        identities: dict[str, CanonicalSourceIdentity] = {}
        for evidence_id in evidence_ids:
            evidence = frozen_evidence.get(evidence_id)
            if evidence is None:
                return None, ProvenanceFailure(
                    "blocked_missing_evidence",
                    "foresight_evidence_not_bound_to_snapshot",
                )
            document_id = str(evidence.get("source_document_id") or "").strip()
            frozen = _frozen_identity(evidence)
            if not document_id or frozen is None:
                return None, ProvenanceFailure(
                    "blocked_untrusted_provenance",
                    "canonical_source_identity_missing",
                )
            current = self.repository.canonical_source_identity_for_document(
                document_id
            )
            if current is None:
                return None, ProvenanceFailure(
                    "blocked_untrusted_provenance",
                    "canonical_source_identity_unresolved",
                )
            if str(frozen.get("identity_sha256") or "") != current.identity_sha256:
                return None, ProvenanceFailure(
                    "deferred_stale_snapshot",
                    "canonical_source_identity_changed_since_snapshot",
                )
            identities[evidence_id] = current
        return identities, None

    def canonicalize(
        self,
        request: ForesightOrchestrationRequest,
        snapshot: DossierSnapshot,
    ) -> tuple[CanonicalizedProvenance | None, ProvenanceFailure | None]:
        required_ids = tuple(
            dict.fromkeys(
                [
                    *(item.evidence_id for item in request.observations),
                    *(
                        evidence_id
                        for branch in request.convergence.branches
                        for evidence_id in branch.evidence_ids
                    ),
                ]
            )
        )
        identities, failure = self.identities(snapshot, required_ids)
        if failure is not None:
            return None, failure
        assert identities is not None

        observations: list[TrajectoryObservation] = []
        for item in request.observations:
            identity = identities[item.evidence_id]
            if (
                item.dossier_id != request.dossier_id
                or item.source_id != identity.source_id
                or item.independence_group != identity.independence_group
                or item.provenance_kind != identity.provenance_kind
            ):
                return None, ProvenanceFailure(
                    "blocked_untrusted_provenance",
                    "caller_source_identity_mismatch",
                )
            observations.append(
                replace(
                    item,
                    source_id=identity.source_id,
                    independence_group=identity.independence_group,
                    provenance_kind=identity.provenance_kind,
                )
            )

        branches: list[ConvergenceBranch] = []
        branch_identities: list[CanonicalSourceIdentity] = []
        for item in request.convergence.branches:
            branch_sources = {
                identities[evidence_id].source_id for evidence_id in item.evidence_ids
            }
            if len(branch_sources) != 1:
                return None, ProvenanceFailure(
                    "blocked_untrusted_provenance",
                    "convergence_branch_mixes_canonical_sources",
                )
            identity = identities[item.evidence_ids[0]]
            if (
                item.source_id != identity.source_id
                or item.actor_id != identity.actor_id
                or item.actor_kind != identity.actor_kind
                or item.independence_group != identity.independence_group
                or item.provenance_kind != identity.provenance_kind
            ):
                return None, ProvenanceFailure(
                    "blocked_untrusted_provenance",
                    "caller_source_identity_mismatch",
                )
            branches.append(
                replace(
                    item,
                    actor_id=identity.actor_id,
                    actor_kind=identity.actor_kind,
                    source_id=identity.source_id,
                    independence_group=identity.independence_group,
                    provenance_kind=identity.provenance_kind,
                    counts_as_independent=identity.counts_as_independent,
                )
            )
            branch_identities.append(identity)

        minimum = request.convergence.minimum_independent_branches
        independent = [item for item in branch_identities if item.counts_as_independent]
        if (
            len(independent) < minimum
            or len({item.source_id for item in independent}) < minimum
            or len({item.owner_id for item in independent}) < minimum
            or len({item.canonical_work_id for item in independent}) < minimum
        ):
            return None, ProvenanceFailure(
                "deferred_insufficient_convergence",
                "canonical_independence_not_established",
            )

        groups = tuple(sorted({item.independence_group for item in independent}))
        caller_groups = set(request.coverage.observed_source_groups)
        if caller_groups != set(groups):
            return None, ProvenanceFailure(
                "blocked_untrusted_provenance",
                "caller_coverage_identity_mismatch",
            )
        coverage = replace(
            request.coverage,
            expected_source_groups=groups,
            observed_source_groups=groups,
        )
        return (
            CanonicalizedProvenance(
                tuple(observations),
                tuple(branches),
                coverage,
                tuple(branch_identities),
            ),
            None,
        )

    def canonical_source_ids(
        self,
        snapshot: DossierSnapshot,
        evidence_ids: tuple[str, ...],
    ) -> tuple[tuple[str, ...] | None, ProvenanceFailure | None]:
        identities, failure = self.identities(snapshot, evidence_ids)
        if failure is not None:
            return None, failure
        assert identities is not None
        return tuple(sorted({item.source_id for item in identities.values()})), None


__all__ = [
    "CanonicalProvenanceResolver",
    "CanonicalizedProvenance",
    "ProvenanceFailure",
]
