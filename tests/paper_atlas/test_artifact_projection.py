from __future__ import annotations

import importlib

import pytest
from pydantic import ValidationError

from tests.paper_atlas._builder_support import current_seed_atlas


def projection_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.artifact_projection")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 artifact projector is missing: {exc}")


def test_legacy_seed_is_diagnostic_only_and_cannot_project() -> None:
    module = projection_module()
    legacy = current_seed_atlas().model_copy(update={"schema_version": 1})
    with pytest.raises(ValueError, match="schema version"):
        module.PaperAtlasArtifactProjector.require_current_seed(legacy)


def test_research_bundle_requires_all_mandatory_operations() -> None:
    module = projection_module()
    with pytest.raises(ValueError, match="mandatory"):
        module.Task4ResearchBundle.create(accepted_operations=())


def _claim(models, proposition: str = "The method is evidence bound."):
    return models.EvidenceBoundClaim(
        proposition=proposition,
        claim_type="fact",
        confidence=0.9,
        evidence_ids=("ev-a",),
        completion_relevance="critical",
        subject_refs=("paper-focus",),
    )


def _ref(
    models,
    object_id: str,
    *,
    kind: str = "node",
    reference_type: str = "hypothesis",
):
    return models.GraphObjectReference(
        reference_type=reference_type,
        object_kind=kind,
        object_id=object_id,
        object_sha256="a" * 64,
        evidence_ids=("ev-a",),
    )


def _accepted_operations(module):
    models = importlib.import_module("getinfo.paper_atlas.operation_models")
    claim = _claim(models)
    claim_hash = "c" * 64
    gap_hash = "d" * 64
    payloads = {
        "paper_walkthrough": models.PaperWalkthrough(
            problem=claim,
            method_component_refs=(_ref(models, "method"),),
            evaluation_claims=(
                _claim(models, "The evaluation reports a gain."),
            ),
            limitation_claims=(
                _claim(models, "The evaluation covers one dataset."),
            ),
        ),
        "nearest_neighbor_search": models.NearestNeighborAnalysis(
            neighbors=(
                models.NeighborAssessment(
                    canonical_paper_id="paper-neighbor",
                    basis="method",
                    disposition="neighbor",
                    rationale="It uses the same bounded method.",
                    evidence_ids=("ev-a",),
                ),
            )
        ),
        "ancestry_analysis": models.AncestryAnalysis(
            candidate_edge_refs=(
                _ref(models, "candidate-lineage", kind="edge"),
            )
        ),
        "competing_route_analysis": models.CompetingRouteAnalysis(
            routes=(
                models.CompetingRoute(
                    route_ref=_ref(models, "route-a", kind="edge"),
                    label="Route A",
                    rationale="A bounded alternative.",
                    evidence_ids=("ev-a",),
                ),
                models.CompetingRoute(
                    route_ref=_ref(models, "route-b", kind="edge"),
                    label="Route B",
                    rationale="A second bounded alternative.",
                    evidence_ids=("ev-a",),
                ),
            ),
            comparison_dimensions=("accuracy",),
        ),
        "missing_evidence_search": models.MissingEvidenceAudit(
            audited_claim_sha256s=(claim_hash,),
        ),
        "novelty_analysis": models.NoveltyAnalysis(
            unproven_questions=(
                _claim(models, "Whether the gain transfers remains open."),
            )
        ),
        "skeptical_critique": models.SkepticalCritique(
            gate_decision="accept",
            alternative_explanations=(
                _claim(models, "Dataset choice may explain part of the gain."),
            ),
        ),
        "targeted_research": models.TargetedResearchRound(
            addressed_gap_sha256s=(gap_hash,),
            unchanged_object_refs=(
                _ref(models, "unchanged-method"),
            ),
            experiment_impact="unchanged",
        ),
        "opportunity_analysis": models.OpportunityAnalysis(
            rejected_candidate_refs=(
                _ref(models, "rejected-opportunity", kind="opportunity"),
            )
        ),
        "experiment_compilation": models.ExperimentCompilation(
            opportunity_blueprint_bindings=(
                models.OpportunityBlueprintBinding(
                    opportunity_ref=_ref(
                        models,
                        "opportunity-a",
                        kind="opportunity",
                        reference_type="authoritative",
                    ),
                    blueprint_ref=_ref(
                        models,
                        "blueprint-a",
                        kind="experiment",
                        reference_type="authoritative",
                    ),
                    binding_evidence_ids=("ev-a",),
                ),
            )
        ),
        "synthesis": models.PaperAtlasSynthesis(
            thesis="The evidence supports a bounded synthesis.",
            claim_sha256s=(claim_hash,),
            object_refs=(_ref(models, "method"),),
            completion_recommendation="complete",
        ),
    }
    accepted = []
    for index, (name, payload) in enumerate(payloads.items(), start=1):
        envelope = models.operation_envelope_model(name)(
            operation_id=name,
            status="completed",
            claims=(claim,),
            evidence_ids=("ev-a",),
            uncertainty=(),
            gaps=(),
            contradictions=(),
            graph_updates=(),
            child_workflow_requests=(),
            payload=payload,
        )
        accepted.append(
            module.AcceptedOperation.create(
                operation_name=name,
                operation_key=f"{name}:1",
                attempt_record_sha256=f"{index:x}" * 64,
                output=envelope,
            )
        )
    return tuple(accepted)


def test_all_operation_objects_round_trip_into_research_bundle() -> None:
    module = projection_module()
    operations = _accepted_operations(module)
    bundle = module.Task4ResearchBundle.create(
        accepted_operations=operations
    )
    restored = module.Task4ResearchBundle.model_validate_json(
        bundle.model_dump_json()
    )
    assert restored == bundle
    assert tuple(
        item.operation_name for item in restored.accepted_operations
    ) == tuple(item.operation_name for item in operations)
    assert restored.accepted_operations[-1].parsed_output.payload.thesis


def test_accepted_operation_rejects_tampered_output_hash() -> None:
    module = projection_module()
    accepted = _accepted_operations(module)[0]
    with pytest.raises(ValidationError, match="output hash"):
        module.AcceptedOperation.model_validate(
            {
                **accepted.model_dump(mode="json"),
                "output_sha256": "0" * 64,
            }
        )
