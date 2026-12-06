from __future__ import annotations

import json
from pathlib import Path

from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _evidence(evidence_id: str) -> dict[str, object]:
    return {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
    }


def _opportunity_evidence() -> list[dict[str, object]]:
    return [
        _evidence("chunk-focus-objective"),
        _evidence("chunk-neighbor-objective"),
    ]


def _chunk(
    chunk_id: str,
    paper_id: str,
    component_type: str,
    text: str,
    **overrides: object,
) -> dict[str, object]:
    value: dict[str, object] = {
        "id": chunk_id,
        "paper_id": paper_id,
        "component_type": component_type,
        "text": text,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
    }
    value.update(overrides)
    return value


def _valid_opportunity(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "opportunity_id": "opportunity-transfer",
        "source_kind": "cross_field_method_transfer",
        "research_problem_reframe": (
            "Can verifier-guided proof search improve constrained code optimization?"
        ),
        "falsifiable_hypothesis": (
            "A verifier-guided search loop improves valid optimized programs by at least 10%."
        ),
        "mechanistic_rationale": (
            "The verifier prunes invalid trajectories while search recombines reusable tactics."
        ),
        "minimum_experiment": {
            "duration": "1 day",
            "steps": [
                "sample 50 constrained optimization tasks",
                "run baseline and verifier-guided candidate",
                "compare validity and objective value",
            ],
        },
        "baseline": "best-of-N generation without verifier feedback",
        "candidate": "best-of-N generation with verifier feedback and repair",
        "metric": "valid-solution rate and median objective improvement",
        "expected_observation": "valid-solution rate rises and objective value improves",
        "disconfirming_observation": "no improvement or higher invalid-program rate",
        "data": "50 public constrained optimization tasks",
        "code": "small Python harness with sandboxed verifier",
        "compute_estimate": "CPU plus less than 5 GPU-hours",
        "evidence_ids": ["chunk-focus-objective", "chunk-neighbor-objective"],
        "uncertainty": 0.42,
        "expires_at": "2027-01-01T00:00:00Z",
        "failure_modes": ["verifier leakage", "benchmark too small"],
        "stop_rule": "stop if validity drops in two consecutive seeded runs",
    }
    value.update(overrides)
    return value


def test_method_anatomy_never_borrows_missing_components_from_neighbor() -> None:
    chunks = [
        _chunk(
            "chunk-focus-problem",
            "paper-focus",
            "problem",
            "We study reliable agent planning.",
        ),
        _chunk(
            "chunk-neighbor-training",
            "paper-neighbor",
            "training_procedure",
            "The neighbor uses reinforcement learning.",
        ),
    ]

    anatomy = MethodAnatomyExtractor().extract(
        "paper-focus",
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert {item.component_type for item in anatomy.components} == {"problem"}
    assert "training_procedure" in anatomy.missing_components
    assert "chunk-neighbor-training" not in anatomy.evidence_ids


def test_novelty_delta_binds_focal_and_comparison_chunks() -> None:
    chunks = [
        _chunk(
            "chunk-focus-objective",
            "paper-focus",
            "objective",
            "We add verifier feedback to the search objective.",
            delta_type="modified",
            basis="author_stated",
        ),
        _chunk(
            "chunk-neighbor-objective",
            "paper-neighbor",
            "objective",
            "The baseline optimizes likelihood without verifier feedback.",
        ),
    ]

    delta = NoveltyAnalyzer().compare(
        "paper-focus",
        ["paper-neighbor"],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    item = delta.deltas[0]
    assert item.delta_type == "modified"
    assert item.basis == "author_stated"
    assert item.focal_chunk_ids == ("chunk-focus-objective",)
    assert item.comparison_chunk_ids == ("chunk-neighbor-objective",)
    assert set(item.evidence_ids) == {
        "chunk-focus-objective",
        "chunk-neighbor-objective",
    }


def test_unsupported_novelty_is_typed_unproven() -> None:
    chunks = [
        _chunk(
            "chunk-focus-architecture",
            "paper-focus",
            "architecture",
            "Our system uses a planner and verifier.",
        ),
        _chunk(
            "chunk-neighbor-architecture",
            "paper-neighbor",
            "architecture",
            "The prior system uses only a planner.",
        ),
    ]

    delta = NoveltyAnalyzer().compare(
        "paper-focus",
        ["paper-neighbor"],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert delta.deltas[0].delta_type == "unproven"
    assert delta.deltas[0].basis == "deterministically_computed"


def test_invalid_or_cross_scope_chunks_cannot_support_novelty() -> None:
    chunks = [
        _chunk(
            "chunk-focus",
            "paper-focus",
            "architecture",
            "A",
            dossier_id="other",
        ),
        _chunk(
            "chunk-neighbor",
            "paper-neighbor",
            "architecture",
            "B",
            privacy_scope="private",
        ),
    ]

    delta = NoveltyAnalyzer().compare(
        "paper-focus",
        ["paper-neighbor"],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert delta.deltas == ()
    assert "cross_dossier_chunk:chunk-focus" in delta.blockers
    assert "privacy_incompatible_chunk:chunk-neighbor" in delta.blockers


def test_opportunity_without_falsifier_is_rejected() -> None:
    raw = _valid_opportunity(falsifiable_hypothesis="")

    candidate = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=_opportunity_evidence(),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert candidate.status == "rejected"
    assert "missing_falsifiable_hypothesis" in candidate.blockers


def test_opportunity_without_experiment_baseline_or_metric_is_rejected() -> None:
    raw = _valid_opportunity(
        minimum_experiment={},
        baseline="",
        metric="",
    )

    candidate = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=_opportunity_evidence(),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert candidate.status == "rejected"
    assert {
        "missing_minimum_experiment",
        "missing_baseline",
        "missing_metric",
    }.issubset(candidate.blockers)


def test_valid_cross_field_transfer_is_experiment_ready_hypothesis() -> None:
    raw = _valid_opportunity()

    candidate = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=_opportunity_evidence(),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert candidate.status == "accepted"
    assert candidate.claim_type == "hypothesis"
    assert candidate.source_kind == "cross_field_method_transfer"
    assert candidate.minimum_experiment["steps"]
    assert candidate.disconfirming_observation
    assert candidate.blockers == ()


def test_opportunity_cannot_be_accepted_without_authoritative_evidence_registry() -> None:
    candidate = OpportunityAnalyzer().normalize_opportunity(_valid_opportunity())

    assert candidate.status == "rejected"
    assert "evidence_registry_missing" in candidate.blockers


def test_opportunity_result_is_deterministic_across_input_order() -> None:
    raw = _valid_opportunity(
        evidence_ids=["chunk-neighbor-objective", "chunk-focus-objective"],
        failure_modes=["benchmark too small", "verifier leakage"],
    )
    reversed_raw = {
        **raw,
        "evidence_ids": list(reversed(raw["evidence_ids"])),
        "failure_modes": list(reversed(raw["failure_modes"])),
    }

    forward = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=_opportunity_evidence(),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )
    reverse = OpportunityAnalyzer().normalize_opportunity(
        reversed_raw,
        evidence=list(reversed(_opportunity_evidence())),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert forward.opportunity_sha256 == reverse.opportunity_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")


def test_fixture_yields_precise_delta_and_executable_extension() -> None:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(encoding="utf-8")
    )

    delta = NoveltyAnalyzer().compare(
        "paper-focus",
        ["paper-neighbor"],
        fixture["chunks"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )
    opportunity = OpportunityAnalyzer().normalize_opportunity(
        fixture["opportunity"],
        evidence=fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert delta.deltas[0].delta_type == "modified"
    assert delta.deltas[0].basis == "author_stated"
    assert opportunity.status == "accepted"
    assert opportunity.minimum_experiment["steps"]
    assert opportunity.metric
    assert opportunity.disconfirming_observation
