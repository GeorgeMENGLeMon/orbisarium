from __future__ import annotations

import importlib

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError


def operation_models():
    try:
        return importlib.import_module("getinfo.paper_atlas.operation_models")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 semantic operation models are missing: {exc}")


def _claim(models, proposition: str = "The method improves recall."):
    return models.EvidenceBoundClaim(
        proposition=proposition,
        claim_type="fact",
        confidence=0.9,
        evidence_ids=("ev-a",),
        completion_relevance="critical",
        subject_refs=("paper-focus",),
    )


def _reference(models, object_id: str = "method-component"):
    return models.GraphObjectReference(
        reference_type="authoritative",
        object_kind="node",
        object_id=object_id,
        object_sha256="a" * 64,
        evidence_ids=("ev-a",),
    )


def test_each_operation_schema_forbids_unknown_and_untyped_nested_values() -> None:
    models = operation_models()
    assert len(models.OPERATION_PAYLOAD_MODELS) == 11
    for name, payload_model in models.OPERATION_PAYLOAD_MODELS.items():
        envelope_model = models.operation_envelope_model(name)
        schema = envelope_model.model_json_schema()
        Draft202012Validator.check_schema(schema)
        objects = []

        def walk(value):
            if isinstance(value, dict):
                if value.get("type") == "object":
                    objects.append(value)
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(schema)
        assert objects, name
        assert all(item.get("additionalProperties") is False for item in objects), name
        assert payload_model.model_config.get("extra") == "forbid"


def test_semantic_minimums_reject_empty_fixture_payloads() -> None:
    models = operation_models()
    empty_payloads = {
        "paper_walkthrough": {},
        "nearest_neighbor_search": {"neighbors": []},
        "ancestry_analysis": {},
        "competing_route_analysis": {"routes": [], "comparison_dimensions": []},
        "missing_evidence_search": {
            "audited_claim_sha256s": [],
            "gaps": [],
            "search_requests": [],
        },
        "novelty_analysis": {"novelty_refs": [], "unproven_questions": []},
        "skeptical_critique": {
            "gate_decision": "accept",
            "blocker_gap_sha256s": [],
            "unsupported_claim_sha256s": [],
            "alternative_explanations": [],
        },
        "targeted_research": {
            "addressed_gap_sha256s": [],
            "observed_object_refs": [],
            "unchanged_object_refs": [],
            "experiment_impact": "unchanged",
        },
        "opportunity_analysis": {
            "accepted_opportunity_refs": [],
            "rejected_candidate_refs": [],
        },
        "experiment_compilation": {"opportunity_blueprint_bindings": []},
        "synthesis": {
            "thesis": "",
            "claim_sha256s": [],
            "object_refs": [],
            "unresolved_gap_sha256s": [],
            "completion_recommendation": "complete",
        },
    }
    for name, payload in empty_payloads.items():
        with pytest.raises(ValidationError):
            models.OPERATION_PAYLOAD_MODELS[name].model_validate(payload)


def test_top_level_evidence_must_equal_nested_union() -> None:
    models = operation_models()
    payload = models.PaperWalkthrough(
        problem=_claim(models),
        prerequisites=(),
        method_component_refs=(_reference(models),),
        evaluation_claims=(_claim(models, "The evaluation reports a gain."),),
        limitation_claims=(_claim(models, "The study covers one dataset."),),
        negative_limitation_ref=None,
    )
    envelope_model = models.operation_envelope_model("paper_walkthrough")
    accepted = envelope_model(
        operation_id="paper_walkthrough",
        status="completed",
        claims=(_claim(models),),
        evidence_ids=("ev-a",),
        uncertainty=(),
        gaps=(),
        contradictions=(),
        graph_updates=(),
        child_workflow_requests=(),
        payload=payload,
    )
    assert accepted.evidence_ids == ("ev-a",)
    with pytest.raises(ValidationError, match="exactly equal"):
        envelope_model.model_validate(
            {
                **accepted.model_dump(mode="json"),
                "evidence_ids": ["ev-a", "ev-padding"],
            }
        )
