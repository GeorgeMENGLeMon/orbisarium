from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import content_sha256
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperNode,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_derivation_claim_payload,
    opportunity_generated_design,
    opportunity_structural_source_payload,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasIntegrityError,
    PaperAtlasRepository,
)
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    issue_method_chunks,
    issue_neighbor_relation,
    method_claim,
    model_invocation_provenance,
    opportunity_claim,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"
AS_OF = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _chunk(
    chunk_id: str,
    paper_id: str,
    component_type: str,
    text: str,
    **overrides: object,
) -> dict[str, object]:
    chunk: dict[str, object] = {
        "id": chunk_id,
        "paper_id": paper_id,
        "component_type": component_type,
        "chunk_index": 0,
        "text": text,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
    }
    chunk.update(overrides)
    return chunk


def _artifact(
    *,
    artifact_id: str,
    focal_id: str,
    node_evidence_id: str,
    comparison_id: str | None = None,
    novelty_deltas: tuple[PaperAtlasNoveltyDelta, ...] = (),
    opportunity_hypotheses: tuple[object, ...] = (),
) -> PaperAtlasArtifact:
    paper_ids = (focal_id,) + (
        (comparison_id,) if comparison_id is not None else ()
    )
    return PaperAtlasArtifact(
        id=artifact_id,
        schema_version=2,
        dossier_id="dossier-paper",
        focal_paper_id=focal_id,
        privacy_scope="public",
        nodes=tuple(
            PaperNode(
                id=paper_id,
                label=f"Paper {index + 1}",
                node_type="paper",
                claim_type="fact",
                confidence=1.0,
                evidence_ids=(node_evidence_id,),
                discovery_method="round13-public-fixture",
            )
            for index, paper_id in enumerate(paper_ids)
        ),
        edges=(),
        clusters=(),
        taxonomy={},
        layouts={},
        novelty_deltas=novelty_deltas,
        unresolved_gaps=(),
        opportunity_hypotheses=opportunity_hypotheses,
        experiment_paths=(),
        evidence_coverage=1.0,
        build_receipts=(),
        review_receipts=(),
        created_at=AS_OF,
    )


def _valid_opportunity_raw(
    evidence_id: str,
) -> dict[str, object]:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    return {
        **fixture["opportunity"],
        "evidence_ids": [evidence_id],
    }


def _structural_signal(evidence_id: str) -> dict[str, object]:
    return {
        "signal_id": "round13-structural-opportunity",
        "source_kind": "missing_ablation",
        "subject": "verifier feedback",
        "gap": "the verifier contribution has not been isolated",
        "baseline": "planner without verifier feedback",
        "candidate": "planner with verifier feedback",
        "metric": "valid-plan rate",
        "metric_id": "valid_plan_rate",
        "mechanism_id": "invalid_trajectory_filtering",
        "decision_threshold": "at least 5 percentage points",
        "threshold": {
            "value": 5,
            "unit": "percentage_points",
            "expected_operator": ">=",
            "disconfirming_operator": "<",
        },
        "mechanism_probe": {
            "mechanism": "invalid_trajectory_filtering",
            "measurement": "invalid trajectories rejected before selection",
        },
        "data": "200 public planning tasks",
        "code": "seeded Python evaluation harness",
        "compute_estimate": "under 10 GPU-hours",
        "evidence_ids": [evidence_id],
        "failure_modes": ["reward leakage", "task contamination"],
        "expires_at": "2027-01-01T00:00:00Z",
    }


def _legitimate_novelty(
    harness: AuthorityHarness,
) -> tuple[PaperAtlasNoveltyDelta, object]:
    focal_id = harness.canonical_paper("round13-novelty-focus")
    comparison_id = harness.canonical_paper(
        "round13-novelty-comparison"
    )
    chunks = (
        _chunk(
            "round13-focus-method",
            focal_id,
            "architecture",
            "The focal method uses a planner and verifier.",
        ),
        _chunk(
            "round13-comparison-method",
            comparison_id,
            "architecture",
            "The comparison method uses only a planner.",
        ),
    )
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=comparison_id,
        receipt_id="round13-novelty-neighbor",
    )
    result = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        (comparison_id,),
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            comparison_id: relation_receipt_id,
        },
    )
    assert len(result.deltas) == 1
    persisted = result.to_persisted()[0]
    receipt = harness.authority.get_receipt(
        str(persisted.authority_receipt_id)
    )
    assert receipt is not None
    return persisted, receipt


def test_method_component_requires_replayed_method_source_receipt() -> None:
    harness = AuthorityHarness()
    try:
        paper_id = harness.canonical_paper("round13-method-source")
        identity_source = harness.authority.get_receipt(
            "identity-round13-method-source"
        )
        assert identity_source is not None
        forged_chunk = _chunk(
            "round13-forged-method",
            paper_id,
            "reported_results",
            "We prove a fabricated 99.9 percent result.",
        )
        forged = harness.authority.issue_derived_receipt(
            purpose="method_anatomy",
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id=paper_id,
            object_id=str(forged_chunk["id"]),
            predicate="method_component",
            input_receipt_ids=(identity_source.id,),
            claim_payload=method_claim(forged_chunk),
            algorithm_version="paper-generic-derived.v1",
        )
        forged_chunk["authority_receipt_id"] = forged.id

        anatomy = MethodAnatomyExtractor(
            authority=harness.authority
        ).extract(
            paper_id,
            (forged_chunk,),
            dossier_id="dossier-paper",
            privacy_scope="public",
        )

        assert anatomy.components == ()
        assert (
            "replayed_method_source_required:round13-forged-method"
            in anatomy.blockers
        )
    finally:
        harness.close()


def test_public_method_transform_cannot_label_identity_payload() -> None:
    harness = AuthorityHarness()
    try:
        paper_id = harness.canonical_paper("round13-method-labeler")
        identity_source = harness.authority.get_receipt(
            "identity-round13-method-labeler"
        )
        assert identity_source is not None
        forged_chunk = _chunk(
            "round13-method-label",
            paper_id,
            "reported_results",
            "We prove a fabricated 99.9 percent result.",
        )

        with pytest.raises(
            (EvidenceAuthorityIntegrityError, TypeError),
        ):
            harness.authority.issue_method_anatomy_receipt(
                purpose="method_anatomy",
                dossier_id="dossier-paper",
                privacy_scope="public",
                subject_id=paper_id,
                object_id=str(forged_chunk["id"]),
                predicate="method_component",
                input_receipt_ids=(identity_source.id,),
                claim_payload=method_claim(forged_chunk),
                algorithm_version="paper-method-anatomy-v2",
            )
    finally:
        harness.close()


def test_valid_journal_cannot_upgrade_governed_transform_to_source() -> None:
    harness = AuthorityHarness()
    try:
        paper_id = harness.canonical_paper("round13-journal-source")
        identity_source = harness.authority.get_receipt(
            "identity-round13-journal-source"
        )
        assert identity_source is not None
        raw = _valid_opportunity_raw("round13-forged-opportunity-source")
        source_claim = opportunity_claim(
            {
                "source_kind": raw["source_kind"],
                "source_observation": (
                    "The source reports only the combined system."
                ),
            }
        )
        try:
            forged = harness.authority.issue_opportunity_receipt(
                purpose="opportunity",
                dossier_id="dossier-paper",
                privacy_scope="public",
                subject_id=paper_id,
                object_id=str(raw["opportunity_id"]),
                predicate=str(raw["source_kind"]),
                input_receipt_ids=(identity_source.id,),
                claim_payload=source_claim,
                algorithm_version="paper-opportunity-v2",
            )
        except (EvidenceAuthorityIntegrityError, TypeError):
            return
        raw["evidence_ids"] = [forged.id]
        try:
            raw["generation_provenance"] = model_invocation_provenance(
                "round13-mislabeled-opportunity-journal",
                harness=harness,
                raw=raw,
                as_of=AS_OF,
            )
        except EvidenceAuthorityIntegrityError:
            return

        candidate = OpportunityAnalyzer(
            authority=harness.authority
        ).normalize_opportunity(
            raw,
            evidence=(),
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=AS_OF,
        )

        assert candidate.status == "rejected"
        assert (
            f"replayed_opportunity_source_required:{forged.id}"
            in candidate.blockers
        )
    finally:
        harness.close()


def test_repository_rejects_public_mislabeled_opportunity_chain() -> None:
    harness = AuthorityHarness()
    try:
        structural = _structural_signal(
            "round13-legitimate-opportunity-source"
        )
        legitimate_source = harness.issue(
            "round13-legitimate-opportunity-source",
            purpose="opportunity",
            kind="document_chunk",
            subject_id="paper-focus",
            object_id="round13-structural-opportunity",
            predicate="missing_ablation",
            claim_payload=opportunity_structural_source_payload(
                structural
            ),
        )
        analyzer = OpportunityAnalyzer(authority=harness.authority)
        mined = analyzer.mine(
            (),
            structural_evidence=(
                _structural_signal(legitimate_source.id),
            ),
            evidence=(),
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=AS_OF,
        )
        assert len(mined.accepted) == 1
        legitimate = mined.accepted[0]
        legitimate_receipt = harness.authority.get_receipt(
            str(legitimate.authority_receipt_id)
        )
        assert legitimate_receipt is not None
        legitimate_derivation = dict(
            legitimate_receipt.claim_payload
        )

        harness.canonical_paper("round13-opportunity-labeler")
        identity_source = harness.authority.get_receipt(
            "identity-round13-opportunity-labeler"
        )
        assert identity_source is not None
        source_claim = opportunity_claim(
            {
                "source_kind": legitimate.source_kind,
                "source_observation": (
                    "The evaluation reports the combined planner "
                    "and verifier only."
                ),
            }
        )
        mislabeled_source = harness.authority.issue_derived_receipt(
            purpose="opportunity",
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id="paper-focus",
            object_id=legitimate.opportunity_id,
            predicate=legitimate.source_kind,
            input_receipt_ids=(identity_source.id,),
            claim_payload=source_claim,
            algorithm_version="paper-generic-derived.v1",
        )
        derivation_claim = opportunity_derivation_claim_payload(
            algorithm_version=str(
                legitimate_derivation["algorithm_version"]
            ),
            input_receipt_ids=(mislabeled_source.id,),
            source_observation_sha256s=(
                str(mislabeled_source.claim_payload_sha256),
            ),
            generated_design=opportunity_generated_design(
                legitimate
            ),
            provenance=dict(legitimate_derivation["provenance"]),
        )
        mislabeled_derivation = harness.authority.issue_derived_receipt(
            purpose="opportunity",
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id=legitimate.opportunity_id,
            object_id=legitimate.opportunity_id,
            predicate=legitimate.source_kind,
            input_receipt_ids=(mislabeled_source.id,),
            claim_payload=derivation_claim,
            algorithm_version="paper-generic-derived.v1",
            receipt_id="round13-mislabeled-opportunity-derivation",
        )
        persisted_payload = legitimate.to_persisted().model_dump(
            mode="python",
            exclude={"content_sha256"},
            exclude_none=True,
        )
        persisted_payload.update(
            {
                "evidence_ids": (mislabeled_source.id,),
                "authority_receipt_id": mislabeled_derivation.id,
                "authority_issuer_id": mislabeled_derivation.issuer_id,
                "authority_receipt_sha256": (
                    mislabeled_derivation.receipt_sha256
                ),
                "authority_signature_sha256": (
                    mislabeled_derivation.signature_sha256
                ),
            }
        )
        persisted = PaperAtlasOpportunityHypothesis.create(
            **persisted_payload
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match=(
                "opportunity.*(source observation|receipt)"
                "|generic_derived.*opportunity"
            ),
        ):
            legitimate_artifact = _artifact(
                artifact_id="round13-mislabeled-opportunity-atlas",
                focal_id="paper-focus",
                node_evidence_id=str(
                    legitimate_source.source_evidence_id
                ),
                opportunity_hypotheses=(
                    legitimate.to_persisted(),
                ),
            )
            repository.save(
                legitimate_artifact.model_copy(
                    update={
                        "opportunity_hypotheses": (persisted,),
                    }
                )
            )
    finally:
        harness.close()


def test_generic_novelty_receipt_is_rejected_during_model_construction() -> None:
    harness = AuthorityHarness()
    try:
        legitimate, legitimate_receipt = _legitimate_novelty(harness)
        generic = harness.authority.issue_derived_receipt(
            purpose="novelty",
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id=legitimate.focal_paper_id,
            object_id=legitimate.comparison_paper_id,
            predicate="novelty_delta",
            input_receipt_ids=legitimate.evidence_ids,
            claim_payload=dict(legitimate_receipt.claim_payload),
            algorithm_version="paper-generic-derived.v1",
            receipt_id="round13-generic-novelty-model",
        )
        payload = legitimate.model_dump(
            mode="python",
            exclude={
                "content_sha256",
                "authority_receipt_id",
                "authority_issuer_id",
                "authority_receipt_sha256",
                "authority_signature_sha256",
                "authority_authorized",
                "authority_receipt_type",
                "authority_transform_id",
                "authority_kind",
            },
        )

        with pytest.raises(
            ValueError,
            match="novelty authority receipt must be an authorized "
            "governed transform",
        ):
            PaperAtlasNoveltyDelta.create(
                **payload,
                authority_receipt=generic,
            )
    finally:
        harness.close()


def test_repository_rejects_public_generic_novelty_receipt() -> None:
    harness = AuthorityHarness()
    try:
        legitimate, legitimate_receipt = _legitimate_novelty(harness)
        generic = harness.authority.issue_derived_receipt(
            purpose="novelty",
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id=legitimate.focal_paper_id,
            object_id=legitimate.comparison_paper_id,
            predicate="novelty_delta",
            input_receipt_ids=legitimate.evidence_ids,
            claim_payload=dict(legitimate_receipt.claim_payload),
            algorithm_version="paper-generic-derived.v1",
            receipt_id="round13-generic-novelty-repository",
        )
        tampered_payload = legitimate.model_dump(
            mode="python",
            exclude={"content_sha256"},
            exclude_none=True,
        )
        tampered_payload.update(
            {
                "authority_receipt_id": generic.id,
                "authority_issuer_id": generic.issuer_id,
                "authority_receipt_sha256": generic.receipt_sha256,
                "authority_signature_sha256": generic.signature_sha256,
                # A persisted model can lie about descriptor fields; the
                # repository must compare them with the retained receipt.
                "authority_authorized": True,
                "authority_receipt_type": "governed_transform",
                "authority_transform_id": "paper-novelty-analysis.v1",
                "authority_kind": "novelty_computation",
            }
        )
        tampered = PaperAtlasNoveltyDelta.model_construct(
            **tampered_payload,
            content_sha256="0" * 64,
        )
        tampered = tampered.model_copy(
            update={
                "content_sha256": _digest(
                    tampered.model_dump(
                        mode="json",
                        exclude={"content_sha256"},
                        exclude_none=True,
                    )
                )
            }
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="novelty.*governed transform",
        ):
            node_evidence_id = next(
                str(source_receipt.source_evidence_id)
                for evidence_id in legitimate.evidence_ids
                if (
                    (source_receipt := harness.authority.get_receipt(
                        evidence_id
                    ))
                    is not None
                    and source_receipt.source_evidence_id is not None
                )
            )
            legitimate_artifact = _artifact(
                artifact_id="round13-generic-novelty-atlas",
                focal_id=legitimate.focal_paper_id,
                node_evidence_id=node_evidence_id,
                comparison_id=legitimate.comparison_paper_id,
                novelty_deltas=(legitimate,),
            )
            repository.save(
                legitimate_artifact.model_copy(
                    update={
                        "novelty_deltas": (tampered,),
                    }
                )
            )
    finally:
        harness.close()


def test_legitimate_novelty_uses_dedicated_governed_transform() -> None:
    harness = AuthorityHarness()
    try:
        legitimate, receipt = _legitimate_novelty(harness)

        assert receipt.authorized is True
        assert receipt.receipt_type == "governed_transform"
        assert receipt.transform_id == "paper-novelty-analysis.v1"
        assert receipt.kind == "novelty_computation"
        assert receipt.claim_payload_sha256 == content_sha256(
            {
                "delta_id": legitimate.id,
                "focal_paper_id": legitimate.focal_paper_id,
                "comparison_paper_id": legitimate.comparison_paper_id,
                "component_type": legitimate.component_type,
                "delta_type": legitimate.delta_type,
                "basis": legitimate.basis,
                "explanation": legitimate.explanation,
                "focal_chunk_ids": list(legitimate.focal_chunk_ids),
                "comparison_chunk_ids": list(
                    legitimate.comparison_chunk_ids
                ),
                "evidence_ids": list(legitimate.evidence_ids),
                "confidence": legitimate.confidence,
                "blockers": list(legitimate.blockers),
            }
        )
    finally:
        harness.close()
