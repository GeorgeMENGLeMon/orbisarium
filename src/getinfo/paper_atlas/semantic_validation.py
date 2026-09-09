from __future__ import annotations

from collections.abc import Iterable

from getinfo.paper_atlas.build_state import CanonicalGap
from getinfo.paper_atlas.contracts import PaperAtlasOperationName
from getinfo.paper_atlas.convergence import (
    SemanticRoundSnapshot,
    canonical_claim_sha256,
    canonical_contradiction_sha256,
    canonical_gap_sha256,
)
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.integrity import (
    EvidenceAuthorityPort,
    privacy_allows,
)
from getinfo.paper_atlas.operation_models import (
    EvidenceBoundClaim,
    GraphObjectReference,
    OperationEnvelope,
)
from getinfo.paper_atlas.projection_records import AcceptedOperation
from getinfo.paper_atlas.source_corroboration import CorroboratedClaim


def _receipt_hashes(
    evidence_ids: Iterable[str],
    *,
    authority: EvidenceAuthorityPort,
    dossier_id: str,
    privacy_scope: str,
) -> tuple[str, ...]:
    hashes: list[str] = []
    for evidence_id in sorted(set(evidence_ids)):
        receipt = authority.get_receipt(evidence_id)
        if (
            receipt is None
            or not receipt.authorized
            or receipt.dossier_id != dossier_id
            or not privacy_allows(receipt.privacy_scope, privacy_scope)
            or receipt.receipt_sha256 is None
        ):
            raise ValueError(
                f"operation evidence is not authoritative: {evidence_id}"
            )
        hashes.append(receipt.receipt_sha256)
    return tuple(sorted(set(hashes)))


def claim_sha256(
    claim: EvidenceBoundClaim,
    *,
    authority: EvidenceAuthorityPort,
    dossier_id: str,
    privacy_scope: str,
) -> str:
    return canonical_claim_sha256(
        proposition=claim.proposition,
        claim_type=claim.claim_type,
        subject_refs=claim.subject_refs,
        evidence_receipt_sha256s=_receipt_hashes(
            claim.evidence_ids,
            authority=authority,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        ),
    )


def gap_record(gap: object) -> CanonicalGap:
    return CanonicalGap(
        gap_sha256=canonical_gap_sha256(
            gap_kind=gap.gap_kind,
            severity=gap.severity,
            subject_refs=gap.subject_refs,
            question=gap.question,
            required_evidence_kind=gap.required_evidence_kind,
        ),
        severity=gap.severity,
    )


def _known_authoritative_refs(
    dependencies: AuthoritativeDependencySnapshot,
) -> set[tuple[str, str]]:
    refs = {
        (ref.object_id, ref.content_sha256)
        for output in dependencies.outputs
        for ref in output.object_refs
    }
    refs.update(
        (item.blueprint_id, item.blueprint_sha256)
        for item in dependencies.experiment_blueprints
    )
    return refs


def _walk_refs(value: object) -> tuple[GraphObjectReference, ...]:
    refs: dict[tuple[str, str], GraphObjectReference] = {}

    def visit(item: object) -> None:
        if isinstance(item, GraphObjectReference):
            refs[(item.object_id, item.object_sha256)] = item
        elif hasattr(item, "model_fields"):
            for name in item.__class__.model_fields:
                visit(getattr(item, name))
        elif isinstance(item, (tuple, list)):
            for child in item:
                visit(child)

    visit(value)
    return tuple(refs[key] for key in sorted(refs))


def _accepted_claims(
    operations: tuple[AcceptedOperation, ...],
    *,
    authority: EvidenceAuthorityPort,
    dossier_id: str,
    privacy_scope: str,
) -> dict[str, EvidenceBoundClaim]:
    claims: dict[str, EvidenceBoundClaim] = {}
    for operation in operations:
        envelope = operation.parsed_output
        nested = tuple(envelope.claims)
        payload = envelope.payload
        for value in payload.__class__.model_fields:
            item = getattr(payload, value)
            if isinstance(item, EvidenceBoundClaim):
                nested += (item,)
            elif isinstance(item, tuple):
                nested += tuple(
                    child
                    for child in item
                    if isinstance(child, EvidenceBoundClaim)
                )
        for claim in nested:
            claims[
                claim_sha256(
                    claim,
                    authority=authority,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                )
            ] = claim
    return claims


def validate_operation_semantics(
    *,
    operation_name: PaperAtlasOperationName,
    envelope: OperationEnvelope[object],
    prior_operations: tuple[AcceptedOperation, ...],
    dependencies: AuthoritativeDependencySnapshot,
    context_evidence_ids: tuple[str, ...],
    authority: EvidenceAuthorityPort,
) -> None:
    if envelope.operation_id != operation_name:
        raise ValueError("operation identity mismatch")
    if not set(envelope.evidence_ids) <= set(context_evidence_ids):
        raise ValueError("evidence_outside_context")
    _receipt_hashes(
        envelope.evidence_ids,
        authority=authority,
        dossier_id=dependencies.seed_artifact.dossier_id,
        privacy_scope=dependencies.seed_artifact.privacy_scope,
    )
    known_refs = _known_authoritative_refs(dependencies)
    for ref in _walk_refs(envelope):
        if (
            ref.reference_type == "authoritative"
            and (ref.object_id, ref.object_sha256) not in known_refs
        ):
            raise ValueError("unknown_authoritative_object_ref")

    prior_claims = _accepted_claims(
        prior_operations,
        authority=authority,
        dossier_id=dependencies.seed_artifact.dossier_id,
        privacy_scope=dependencies.seed_artifact.privacy_scope,
    )
    prior_gaps = {
        gap_record(item).gap_sha256
        for operation in prior_operations
        for item in operation.parsed_output.gaps
    }
    current_gaps = {
        gap_record(item).gap_sha256 for item in envelope.gaps
    }
    known_gaps = prior_gaps | current_gaps
    if any(
        not set(request.gap_sha256s) <= known_gaps
        for request in envelope.child_workflow_requests
    ):
        raise ValueError("investigation request references unknown gaps")
    payload = envelope.payload
    if operation_name == "missing_evidence_search" and not set(
        payload.audited_claim_sha256s
    ) <= set(prior_claims):
        raise ValueError("missing evidence audit references unknown claims")
    if operation_name == "skeptical_critique":
        if not set(payload.unsupported_claim_sha256s) <= set(prior_claims):
            raise ValueError("critic references unknown claims")
        if not set(payload.blocker_gap_sha256s) <= (
            known_gaps
        ):
            raise ValueError("critic references unknown gaps")
    if operation_name == "targeted_research" and not set(
        payload.addressed_gap_sha256s
    ) <= prior_gaps:
        raise ValueError("targeted research references unknown gaps")
    if operation_name == "synthesis":
        all_claims = _accepted_claims(
            prior_operations,
            authority=authority,
            dossier_id=dependencies.seed_artifact.dossier_id,
            privacy_scope=dependencies.seed_artifact.privacy_scope,
        )
        if not set(payload.claim_sha256s) <= set(all_claims):
            raise ValueError("synthesis references unknown claims")


def semantic_snapshot(
    *,
    round_no: int,
    operations: tuple[AcceptedOperation, ...],
    open_gaps: tuple[CanonicalGap, ...],
    dependencies: AuthoritativeDependencySnapshot,
    authority: EvidenceAuthorityPort,
) -> SemanticRoundSnapshot:
    dossier_id = dependencies.seed_artifact.dossier_id
    privacy_scope = dependencies.seed_artifact.privacy_scope
    claims = _accepted_claims(
        operations,
        authority=authority,
        dossier_id=dossier_id,
        privacy_scope=privacy_scope,
    )
    known_kind = {
        (ref.object_id, ref.content_sha256): ref.kind
        for output in dependencies.outputs
        for ref in output.object_refs
    }
    known_kind.update(
        {
            (item.blueprint_id, item.blueprint_sha256): "experiment"
            for item in dependencies.experiment_blueprints
        }
    )
    refs = {
        (ref.object_id, ref.object_sha256)
        for operation in operations
        for ref in _walk_refs(operation.parsed_output)
        if ref.reference_type == "authoritative"
    }
    relation_hashes = tuple(
        sorted(
            object_hash
            for object_id, object_hash in refs
            if known_kind.get((object_id, object_hash))
            in {"lineage_edge", "relation"}
        )
    )
    experiments = tuple(
        sorted(
            object_hash
            for object_id, object_hash in refs
            if known_kind.get((object_id, object_hash)) == "experiment"
        )
    )
    contradictions: dict[str, bool] = {}
    receipt_hashes: set[str] = set()
    for operation in operations:
        envelope = operation.parsed_output
        receipt_hashes.update(
            _receipt_hashes(
                envelope.evidence_ids,
                authority=authority,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
        )
        for item in envelope.contradictions:
            item_hash = canonical_contradiction_sha256(
                proposition=item.proposition,
                severity=item.severity,
                evidence_receipt_sha256s=_receipt_hashes(
                    item.evidence_ids,
                    authority=authority,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                ),
            )
            contradictions[item_hash] = (
                item.resolution == "open"
                and item.severity in {"high", "critical"}
            )
    return SemanticRoundSnapshot.create(
        round_no=round_no,
        high_confidence_relation_sha256s=relation_hashes,
        novel_claim_sha256s=tuple(sorted(claims)),
        contradiction_sha256s=tuple(sorted(contradictions)),
        experiment_blueprint_sha256s=experiments,
        open_critical_gap_sha256s=tuple(
            sorted(
                item.gap_sha256
                for item in open_gaps
                if item.status == "open" and item.severity == "critical"
            )
        ),
        authority_receipt_sha256s=tuple(sorted(receipt_hashes)),
        open_high_critical_contradiction_sha256s=tuple(
            sorted(
                item_hash
                for item_hash, is_open in contradictions.items()
                if is_open
            )
        ),
    )


def corroboration_claims(
    *,
    operations: tuple[AcceptedOperation, ...],
    dependencies: AuthoritativeDependencySnapshot,
    authority: EvidenceAuthorityPort,
) -> tuple[CorroboratedClaim, ...]:
    claims = _accepted_claims(
        operations,
        authority=authority,
        dossier_id=dependencies.seed_artifact.dossier_id,
        privacy_scope=dependencies.seed_artifact.privacy_scope,
    )
    return tuple(
        CorroboratedClaim(
            claim_sha256=claim_hash,
            evidence_ids=claim.evidence_ids,
        )
        for claim_hash, claim in sorted(claims.items())
        if claim.completion_relevance == "critical"
        and claim.claim_type in {"fact", "computed_relation"}
    )


__all__ = [
    "claim_sha256",
    "corroboration_claims",
    "gap_record",
    "semantic_snapshot",
    "validate_operation_semantics",
]
