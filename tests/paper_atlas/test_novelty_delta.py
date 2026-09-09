from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    issue_method_chunks,
    issue_neighbor_relation,
    model_invocation_provenance,
    opportunity_claim,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _evidence(
    evidence_id: str,
    *,
    paper_id: str,
    predicate: str = "cross_field_method_transfer",
    content: dict[str, object] | None = None,
) -> dict[str, object]:
    bound_content = content or {
        "paper_id": paper_id,
        "feature": predicate,
        "values": [evidence_id],
    }
    return {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
        "paper_ids": [paper_id],
        "predicate": predicate,
        "content": bound_content,
        "content_sha256": hashlib.sha256(
            json.dumps(
                bound_content,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
    }


def _opportunity_evidence(
    raw: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    opportunity = raw or _valid_opportunity()
    claim = opportunity_claim(opportunity)
    return [
        _evidence(
            "opportunity-focus-evidence",
            paper_id="paper-focus",
            predicate=str(opportunity["source_kind"]),
            content=claim,
        ),
        _evidence(
            "opportunity-neighbor-evidence",
            paper_id="paper-neighbor",
            predicate=str(opportunity["source_kind"]),
            content=claim,
        ),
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
            "controls": ["same tasks, model, budget and decoding parameters"],
            "seeds": [1, 2, 3, 4, 5],
            "evaluation_protocol": "paired bootstrap confidence interval",
            "decision_threshold": "at least 10%",
            "metric_id": "valid_solution_rate",
            "outcome_predicates": {
                "expected": {
                    "metric_id": "valid_solution_rate",
                    "operator": ">=",
                    "value": 10,
                    "unit": "percent",
                    "population": "50 public constrained optimization tasks",
                    "evaluation_window": "one fixed five-seed evaluation",
                },
                "disconfirming": {
                    "metric_id": "valid_solution_rate",
                    "operator": "<",
                    "value": 10,
                    "unit": "percent",
                    "population": "50 public constrained optimization tasks",
                    "evaluation_window": "one fixed five-seed evaluation",
                },
            },
            "mechanism_probe": {
                "mechanism_id": "verifier_invalid_trajectory_pruning",
                "mediator_metric_id": "pre_repair_rejection_rate",
                "treatment": (
                    "best-of-N generation with verifier feedback and repair"
                ),
                "control": "best-of-N generation without verifier feedback",
                "population": "50 public constrained optimization tasks",
                "evaluation_window": "one fixed five-seed evaluation",
                "expected_contrast": {
                    "operator": ">",
                    "value": 0,
                    "unit": "percentage_points",
                },
                "disconfirming_contrast": {
                    "operator": "<=",
                    "value": 0,
                    "unit": "percentage_points",
                },
            },
        },
        "gap": "verifier feedback has not been isolated at equal search budget",
        "baseline": "best-of-N generation without verifier feedback",
        "candidate": "best-of-N generation with verifier feedback and repair",
        "metric": "valid-solution rate and median objective improvement",
        "metric_id": "valid_solution_rate",
        "mechanism_id": "verifier_invalid_trajectory_pruning",
        "expected_observation": "valid-solution rate rises and objective value improves",
        "disconfirming_observation": "no improvement or higher invalid-program rate",
        "data": "50 public constrained optimization tasks",
        "code": "small Python harness with sandboxed verifier",
        "compute_estimate": "CPU plus less than 5 GPU-hours",
        "evidence_ids": [
            "opportunity-focus-evidence",
            "opportunity-neighbor-evidence",
        ],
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
    harness = AuthorityHarness()
    issue_method_chunks(harness, chunks)

    anatomy = MethodAnatomyExtractor(authority=harness.authority).extract(
        "paper-focus",
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert {item.component_type for item in anatomy.components} == {"problem"}
    assert "training_procedure" in anatomy.missing_components
    assert "chunk-neighbor-training" not in anatomy.evidence_ids
    harness.close()


def test_novelty_delta_binds_focal_and_comparison_chunks() -> None:
    harness = AuthorityHarness()
    focal_id = harness.canonical_paper("novelty-focus-author-claim")
    neighbor_id = harness.canonical_paper("novelty-neighbor-author-claim")
    chunks = [
        _chunk(
            "chunk-focus-objective",
            focal_id,
            "objective",
            "We add verifier feedback to the search objective.",
            author_claim="We introduce verifier feedback.",
        ),
        _chunk(
            "chunk-neighbor-objective",
            neighbor_id,
            "objective",
            "The baseline optimizes likelihood without verifier feedback.",
        ),
    ]
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=neighbor_id,
        receipt_id="novelty-author-claim-neighbor",
    )

    delta = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        [neighbor_id],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            neighbor_id: relation_receipt_id,
        },
    )

    item = delta.deltas[0]
    assert item.delta_type == "modified"
    assert item.basis == "author_stated"
    assert item.focal_chunk_ids == ("chunk-focus-objective",)
    assert item.comparison_chunk_ids == ("chunk-neighbor-objective",)
    assert {"chunk-focus-objective", "chunk-neighbor-objective"} <= set(
        item.evidence_ids
    )
    assert relation_receipt_id in item.evidence_ids
    harness.close()


def test_unlabelled_novelty_is_computed_from_method_difference() -> None:
    harness = AuthorityHarness()
    focal_id = harness.canonical_paper("novelty-focus-unlabelled")
    neighbor_id = harness.canonical_paper("novelty-neighbor-unlabelled")
    chunks = [
        _chunk(
            "chunk-focus-architecture",
            focal_id,
            "architecture",
            "Our system uses a planner and verifier.",
        ),
        _chunk(
            "chunk-neighbor-architecture",
            neighbor_id,
            "architecture",
            "The prior system uses only a planner.",
        ),
    ]
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=neighbor_id,
        receipt_id="novelty-unlabelled-neighbor",
    )

    delta = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        [neighbor_id],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            neighbor_id: relation_receipt_id,
        },
    )

    assert delta.deltas[0].delta_type == "modified"
    assert delta.deltas[0].basis == "deterministically_computed"
    harness.close()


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


def test_opportunity_without_structured_falsifier_is_rejected() -> None:
    raw = _valid_opportunity()
    experiment = dict(raw["minimum_experiment"])
    experiment.pop("outcome_predicates")
    raw["minimum_experiment"] = experiment

    candidate = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=_opportunity_evidence(),
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert candidate.status == "rejected"
    assert "hypothesis_missing_decision_threshold" in candidate.blockers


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
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert candidate.status == "rejected"
    assert {
        "missing_minimum_experiment",
        "missing_baseline",
        "missing_metric",
    }.issubset(candidate.blockers)


def test_valid_cross_field_transfer_is_experiment_ready_hypothesis() -> None:
    raw = _valid_opportunity()
    evidence = _opportunity_evidence(raw)
    as_of = dt.datetime(2026, 7, 10, tzinfo=dt.UTC)
    harness = AuthorityHarness()
    claim = opportunity_claim(raw)
    for row in evidence:
        paper_id = str(row["paper_ids"][0])
        harness.issue(
            str(row["id"]),
            purpose="opportunity",
            kind="document_chunk",
            subject_id=paper_id,
            object_id=str(raw["opportunity_id"]),
            predicate=str(raw["source_kind"]),
            claim_payload=claim,
        )
    raw["generation_provenance"] = model_invocation_provenance(
        "novelty-delta-opportunity",
        harness=harness,
        raw=raw,
        as_of=as_of,
    )

    candidate = OpportunityAnalyzer(
        authority=harness.authority
    ).normalize_opportunity(
        raw,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=as_of,
    )

    assert candidate.status == "accepted"
    assert candidate.claim_type == "hypothesis"
    assert candidate.source_kind == "cross_field_method_transfer"
    assert candidate.minimum_experiment["steps"]
    assert candidate.disconfirming_observation
    assert candidate.blockers == ()
    harness.close()


def test_opportunity_cannot_be_accepted_without_authoritative_evidence_registry() -> None:
    candidate = OpportunityAnalyzer().normalize_opportunity(
        _valid_opportunity(),
        evidence=None,
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert candidate.status == "rejected"
    assert "repository_authority_missing" in candidate.blockers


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
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )
    reverse = OpportunityAnalyzer().normalize_opportunity(
        reversed_raw,
        evidence=list(reversed(_opportunity_evidence())),
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert forward.opportunity_sha256 == reverse.opportunity_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")


def test_fixture_yields_precise_delta_and_executable_extension() -> None:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(encoding="utf-8")
    )

    harness = AuthorityHarness()
    focal_id = harness.canonical_paper("fixture-focus")
    neighbor_id = harness.canonical_paper("fixture-neighbor")
    paper_ids = {
        "paper-focus": focal_id,
        "paper-neighbor": neighbor_id,
    }
    chunks = [
        {
            **row,
            "paper_id": paper_ids[str(row["paper_id"])],
        }
        for row in fixture["chunks"]
    ]
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=neighbor_id,
        receipt_id="fixture-neighbor-relation",
    )
    delta = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        [neighbor_id],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            neighbor_id: relation_receipt_id,
        },
    )
    opportunity_raw = dict(fixture["opportunity"])
    as_of = dt.datetime(2026, 7, 10, tzinfo=dt.UTC)
    claim = opportunity_claim(opportunity_raw)
    for row in fixture["evidence"]:
        harness.issue(
            str(row["id"]),
            purpose="opportunity",
            kind=str(row["kind"]),
            subject_id=str(row["paper_ids"][0]),
            object_id=str(opportunity_raw["opportunity_id"]),
            predicate=str(opportunity_raw["source_kind"]),
            claim_payload=claim,
        )
    opportunity_raw["generation_provenance"] = (
        model_invocation_provenance(
            "fixture-opportunity",
            harness=harness,
            raw=opportunity_raw,
            as_of=as_of,
        )
    )
    opportunity = OpportunityAnalyzer(
        authority=harness.authority
    ).normalize_opportunity(
        opportunity_raw,
        evidence=fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=as_of,
    )

    assert delta.deltas[0].delta_type == "modified"
    assert delta.deltas[0].basis == "author_stated"
    assert opportunity.status == "accepted"
    assert opportunity.minimum_experiment["steps"]
    assert opportunity.metric
    assert opportunity.disconfirming_observation
    harness.close()
