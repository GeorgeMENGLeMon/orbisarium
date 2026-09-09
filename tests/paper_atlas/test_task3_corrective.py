from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from getinfo.paper_atlas.integrity import relation_endpoint_input_payload
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.models import (
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperEdge,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_structural_source_payload,
)
from getinfo.paper_atlas.relations import RelationMiner
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    issue_method_chunks,
    issue_neighbor_relation,
)


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _bound_evidence(
    evidence_id: str,
    *,
    paper_ids: tuple[str, ...],
    predicate: str,
    content: Mapping[str, object],
    privacy_scope: str = "public",
) -> dict[str, object]:
    return {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": privacy_scope,
        "kind": "document_chunk",
        "authorized": True,
        "paper_ids": list(paper_ids),
        "predicate": predicate,
        "content": dict(content),
        "content_sha256": _digest(content),
    }


def _chunk(
    chunk_id: str,
    paper_id: str,
    component_type: str,
    text: str,
    **overrides: object,
) -> dict[str, object]:
    row: dict[str, object] = {
        "id": chunk_id,
        "paper_id": paper_id,
        "component_type": component_type,
        "text": text,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
    }
    row.update(overrides)
    return row


def test_computed_relation_requires_content_bound_inputs_and_compiles_to_edge() -> None:
    a_content = relation_endpoint_input_payload(
        paper_id="paper-a",
        predicate="dataset_overlap",
        feature="datasets",
        values=["dataset-private"],
    )
    b_content = relation_endpoint_input_payload(
        paper_id="paper-b",
        predicate="dataset_overlap",
        feature="datasets",
        values=["dataset-private"],
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "datasets": {
            "paper-a": ["dataset-public"],
            "paper-b": ["dataset-public"],
        },
        "evidence": [
            _bound_evidence(
                "ev-a",
                paper_ids=("paper-a",),
                predicate="dataset_overlap",
                content=a_content,
            ),
            _bound_evidence(
                "ev-b",
                paper_ids=("paper-b",),
                predicate="dataset_overlap",
                content=b_content,
            ),
        ],
        "relation_evidence": {
            "dataset_overlap:paper-a:paper-b": ["ev-a", "ev-b"],
        },
    }

    result = RelationMiner().mine(corpus, "paper-a")

    assert result.relations == ()
    candidate = next(
        item for item in result.candidates if item.relation == "dataset_overlap"
    )
    assert "computation_content_mismatch:paper-a" in candidate.blockers
    assert "computation_content_mismatch:paper-b" in candidate.blockers

    valid = {
        **corpus,
        "evidence": [
            _bound_evidence(
                "ev-a",
                paper_ids=("paper-a",),
                predicate="dataset_overlap",
                content=relation_endpoint_input_payload(
                    paper_id="paper-a",
                    predicate="dataset_overlap",
                    feature="datasets",
                    values=["dataset-public"],
                ),
            ),
            _bound_evidence(
                "ev-b",
                paper_ids=("paper-b",),
                predicate="dataset_overlap",
                content=relation_endpoint_input_payload(
                    paper_id="paper-b",
                    predicate="dataset_overlap",
                    feature="datasets",
                    values=["dataset-public"],
                ),
            ),
        ],
    }
    harness = AuthorityHarness()
    for evidence_row in valid["evidence"]:
        content = dict(evidence_row["content"])
        paper_id = str(content["paper_id"])
        harness.issue(
            str(evidence_row["id"]),
            purpose="relation",
            kind="document_chunk",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="dataset_overlap",
            claim_payload=content,
        )
    miner = RelationMiner(authority=harness.authority)
    accepted = miner.mine(valid, "paper-a").relations[0]
    edge = accepted.to_paper_edge("edge-dataset-overlap")
    assert edge.relation == "dataset_overlap"
    assert accepted.inputs_sha256 == _digest(
        accepted.model_dump(mode="json")["inputs"]
    )

    polluted = {
        **valid,
        "evidence": [
            *valid["evidence"],
            _bound_evidence(
                "ev-a-unrelated",
                paper_ids=("paper-a",),
                predicate="dataset_overlap",
                content=relation_endpoint_input_payload(
                    paper_id="paper-a",
                    predicate="dataset_overlap",
                    feature="datasets",
                    values=["unrelated-dataset"],
                ),
            ),
        ],
        "relation_evidence": {
            "dataset_overlap:paper-a:paper-b": [
                "ev-a",
                "ev-a-unrelated",
                "ev-b",
            ],
        },
    }
    rejected = miner.mine(polluted, "paper-a")
    assert rejected.relations == ()
    assert any(
        "computation_content_mismatch:ev-a-unrelated:paper-a"
        in item.blockers
        for item in rejected.candidates
    )
    harness.close()


def test_unresolved_reference_and_citing_members_never_form_relations() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "references": {
            "paper-a": ["ref-1"],
            "ghost": ["ref-1"],
        },
        "citing_records": {
            "paper-a": ["citing-1"],
            "ghost": ["citing-1"],
        },
        "evidence": [],
    }

    result = RelationMiner().mine(corpus, "paper-a")

    assert all(item.target_id != "ghost" for item in result.relations)
    assert {
        blocker
        for item in result.candidates
        for blocker in item.blockers
    } >= {
        "unresolved_reference_paper:ghost",
        "unresolved_citing_paper:ghost",
    }


def test_benchmark_math_is_unit_invariant_and_conflicts_fail_closed() -> None:
    def corpus(a_value: float, b_value: float, unit: str) -> dict[str, object]:
        a_record = {
            "paper_id": "paper-a",
            "benchmark_id": "bench-1",
            "metric": "accuracy",
            "value": a_value,
            "unit": unit,
            "direction": "higher_is_better",
        }
        b_record = {
            "paper_id": "paper-b",
            "benchmark_id": "bench-1",
            "metric": "accuracy",
            "value": b_value,
            "unit": unit,
            "direction": "higher_is_better",
        }
        a_content = relation_endpoint_input_payload(
            paper_id="paper-a",
            predicate="benchmark_disagreement",
            feature="benchmark_result",
            values=[a_record],
        )
        b_content = relation_endpoint_input_payload(
            paper_id="paper-b",
            predicate="benchmark_disagreement",
            feature="benchmark_result",
            values=[b_record],
        )
        return {
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "paper_ids": ["paper-a", "paper-b"],
            "evidence": [
                _bound_evidence(
                    "ev-a",
                    paper_ids=("paper-a",),
                    predicate="benchmark_disagreement",
                    content=a_content,
                ),
                _bound_evidence(
                    "ev-b",
                    paper_ids=("paper-b",),
                    predicate="benchmark_disagreement",
                    content=b_content,
                ),
            ],
            "benchmark_results": [
                {**a_record, "evidence_ids": ["ev-a"]},
                {**b_record, "evidence_ids": ["ev-b"]},
            ],
        }

    def authoritative_result(
        value: dict[str, object],
        *,
        threshold: float = 0.15,
    ) -> tuple[object, AuthorityHarness]:
        harness = AuthorityHarness()
        for evidence_row in value["evidence"]:
            content = dict(evidence_row["content"])
            paper_id = str(content["paper_id"])
            harness.issue(
                str(evidence_row["id"]),
                purpose="relation",
                kind="benchmark_record",
                subject_id=paper_id,
                object_id=paper_id,
                predicate="benchmark_disagreement",
                claim_payload=content,
            )
        result = RelationMiner(
            authority=harness.authority,
            benchmark_disagreement_threshold=threshold,
        ).mine(value, "paper-a")
        return result, harness

    fraction, fraction_harness = authoritative_result(
        corpus(0.82, 0.61, "fraction")
    )
    percent, percent_harness = authoritative_result(
        corpus(82.0, 61.0, "percent")
    )
    fraction_relation = next(
        item for item in fraction.relations
        if item.relation == "benchmark_disagreement"
    )
    percent_relation = next(
        item for item in percent.relations
        if item.relation == "benchmark_disagreement"
    )
    assert fraction_relation.score == pytest.approx(0.21)
    assert percent_relation.score == pytest.approx(0.21)
    assert fraction_relation.inputs["normalized_focal_value"] == pytest.approx(0.82)
    assert percent_relation.inputs["normalized_focal_value"] == pytest.approx(0.82)

    conflicted = corpus(0.82, 0.61, "fraction")
    conflicted["benchmark_results"] = [
        *conflicted["benchmark_results"],
        {
            "paper_id": "paper-a",
            "benchmark_id": "bench-1",
            "metric": "accuracy",
            "value": 0.20,
            "unit": "fraction",
            "direction": "higher_is_better",
            "evidence_ids": ["ev-a"],
        },
    ]
    first, conflict_harness = authoritative_result(
        conflicted,
        threshold=0.1,
    )
    reverse = RelationMiner(
        authority=conflict_harness.authority,
        benchmark_disagreement_threshold=0.1,
    ).mine(
        {
            **conflicted,
            "benchmark_results": list(
                reversed(conflicted["benchmark_results"])
            ),
        },
        "paper-a",
    )
    assert first.result_sha256 == reverse.result_sha256
    assert all(
        item.relation != "benchmark_disagreement"
        for item in first.relations
    )
    assert any(
        "conflicting_benchmark_records:bench-1:accuracy:paper-a"
        in item.blockers
        for item in first.candidates
    )
    fraction_harness.close()
    percent_harness.close()
    conflict_harness.close()


def test_method_anatomy_requires_stable_evidence_ids() -> None:
    anatomy = MethodAnatomyExtractor().extract(
        "paper-focus",
        [
            _chunk(
                "",
                "paper-focus",
                "architecture",
                "Planner plus verifier.",
            )
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert anatomy.components == ()
    assert "missing_chunk_id" in anatomy.blockers


def test_novelty_is_derived_for_introduced_removed_combined_and_valid_neighbors() -> None:
    harness = AuthorityHarness()
    focal_id = harness.canonical_paper("corrective-focus")
    neighbor_id = harness.canonical_paper("corrective-neighbor")
    chunks = [
        _chunk(
            "focus-architecture",
            focal_id,
            "architecture",
            "Planner and verifier are composed into one search loop.",
            combines_components=["planner", "verifier"],
        ),
        _chunk(
            "focus-objective",
            focal_id,
            "objective",
            "Optimize verifier-approved reward.",
        ),
        _chunk(
            "neighbor-training",
            neighbor_id,
            "training_procedure",
            "Train with supervised trajectories.",
        ),
        _chunk(
            "neighbor-architecture",
            neighbor_id,
            "architecture",
            "Planner and verifier are separate modules.",
            component_parts=["planner", "verifier"],
        ),
    ]
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=neighbor_id,
        receipt_id="corrective-novelty-neighbor",
    )

    result = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        [neighbor_id, "ghost"],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            neighbor_id: relation_receipt_id,
        },
    )

    by_component = {
        item.component_type: item
        for item in result.deltas
        if item.comparison_paper_id == neighbor_id
    }
    assert by_component["objective"].delta_type == "unproven"
    assert "missing_comparison_extraction" in by_component["objective"].blockers
    assert by_component["training_procedure"].delta_type == "unproven"
    assert "missing_focal_extraction" in by_component["training_procedure"].blockers
    assert by_component["architecture"].delta_type == "combined"
    assert by_component["objective"].comparison_chunk_ids == ()
    assert by_component["training_procedure"].focal_chunk_ids == ()
    assert "unresolved_comparison_paper:ghost" in result.blockers
    assert result.comparison_paper_ids == (neighbor_id,)
    persisted = result.to_persisted()
    assert {item.delta_type for item in persisted} == {
        "unproven",
        "combined",
    }
    assert all(item.dossier_id == "dossier-paper" for item in persisted)
    harness.close()


def test_opportunity_mining_derives_contract_and_rejects_vague_falsifiability() -> None:
    structural = [
        {
            "signal_id": "gap-verifier",
            "source_kind": "missing_ablation",
            "subject": "verifier feedback in long-horizon search",
            "gap": "the verifier contribution has not been isolated",
            "baseline": "planner without verifier feedback",
            "candidate": "same planner with verifier feedback",
            "metric": "valid-plan rate",
            "metric_id": "valid_plan_rate",
            "mechanism_id": "verifier_invalid_trajectory_filtering",
            "decision_threshold": "at least 5 percentage points",
            "threshold": {
                "value": 5,
                "unit": "percentage_points",
                "expected_operator": ">=",
                "disconfirming_operator": "<",
            },
            "mechanism_probe": {
                "mechanism": "verifier_invalid_trajectory_filtering",
                "measurement": "invalid trajectories rejected before selection",
                "expected_effect": "rejection mediates the valid-plan gain",
                "disconfirming_effect": "gain occurs without changed rejection",
            },
            "data": "200 public planning tasks",
            "code": "seeded Python evaluation harness",
            "compute_estimate": "under 10 GPU-hours",
            "evidence_ids": ["ev-gap"],
            "failure_modes": ["reward leakage", "task contamination"],
            "expires_at": "2027-01-01T00:00:00Z",
        }
    ]
    claim = opportunity_structural_source_payload(structural[0])
    evidence = [
        _bound_evidence(
            "ev-gap",
            paper_ids=("paper-focus",),
            predicate="missing_ablation",
            content=claim,
        )
    ]
    harness = AuthorityHarness()
    harness.issue(
        "ev-gap",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="gap-verifier",
        predicate="missing_ablation",
        claim_payload=claim,
    )
    analyzer = OpportunityAnalyzer(authority=harness.authority)

    mined = analyzer.mine(
        (),
        structural_evidence=structural,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert len(mined.accepted) == 1
    opportunity = mined.accepted[0]
    assert opportunity.source_kind == "missing_ablation"
    assert len(opportunity.minimum_experiment["steps"]) >= 3
    assert opportunity.minimum_experiment["decision_threshold"]
    assert opportunity.disconfirming_observation
    persisted = opportunity.to_persisted()
    assert persisted.content_sha256
    assert persisted.minimum_experiment["decision_threshold"]

    vague = {
        **opportunity.model_dump(mode="json"),
        "minimum_experiment": {"steps": ["try it"]},
        "baseline": "old",
        "candidate": "new",
        "metric": "better",
        "expected_observation": "better",
        "disconfirming_observation": "not better",
        "falsifiable_hypothesis": "new is better",
        "opportunity_id": "vague",
    }
    vague.pop("opportunity_sha256")
    rejected = analyzer.normalize_opportunity(
        vague,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )
    assert rejected.status == "rejected"
    assert {
        "hypothesis_missing_decision_threshold",
        "metric_not_operational",
        "minimum_experiment_not_reproducible",
    }.issubset(rejected.blockers)
    harness.close()


def test_opportunity_arguments_and_ids_are_authoritative_and_deterministic() -> None:
    analyzer = OpportunityAnalyzer()
    with pytest.raises(TypeError):
        analyzer.normalize_opportunity({})  # type: ignore[call-arg]

    evidence = [
        _bound_evidence(
            "ev-gap",
            paper_ids=("paper-focus",),
            predicate="missing_ablation",
            content={"paper_id": "paper-focus", "feature": "gap", "values": ["x"]},
        )
    ]
    raw = {
        "opportunity_id": "duplicate-id",
        "source_kind": "missing_ablation",
        "research_problem_reframe": "How much does component X contribute?",
        "falsifiable_hypothesis": (
            "Component X improves valid-plan rate by at least 5 percentage points."
        ),
        "mechanistic_rationale": "X filters invalid trajectories before selection.",
        "minimum_experiment": {
            "steps": ["sample 200 tasks", "run five seeded baselines", "compare rates"],
            "controls": ["same model and decoding budget"],
            "seeds": [1, 2, 3, 4, 5],
            "evaluation_protocol": "paired bootstrap confidence interval",
            "decision_threshold": "at least 5 percentage points",
        },
        "baseline": "planner without X",
        "candidate": "same planner with X",
        "metric": "valid-plan rate",
        "expected_observation": "candidate exceeds baseline by at least 5 points",
        "disconfirming_observation": "gain is below 5 points or reverses",
        "data": "200 public tasks",
        "code": "seeded evaluation harness",
        "compute_estimate": "under 10 GPU-hours",
        "evidence_ids": ["ev-gap"],
        "uncertainty": 0.4,
        "expires_at": "2027-01-01T00:00:00Z",
        "failure_modes": ["leakage", "underpowered sample"],
        "stop_rule": "stop after five seeds and reject below threshold",
    }
    with pytest.raises(ValueError, match="conflicting duplicate opportunity_id"):
        analyzer.mine(
            iter((raw, {**raw, "candidate": "different candidate"})),
            evidence=iter(evidence),
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
        )


def test_persisted_novelty_and_opportunity_are_typed_and_scope_bound() -> None:
    novelty = PaperAtlasNoveltyDelta.create(
        id="delta-1",
        focal_paper_id="paper-a",
        comparison_paper_id="paper-b",
        component_type="objective",
        delta_type="modified",
        basis="deterministically_computed",
        claim_type="computed_relation",
        confidence=0.8,
        explanation="The focal objective adds verifier feedback.",
        dossier_id="dossier-paper",
        privacy_scope="public",
        evidence_ids=("ev-b", "ev-a", "ev-a"),
        focal_chunk_ids=("ev-a", "ev-a"),
        comparison_chunk_ids=("ev-b", "ev-b"),
        discovery_method="method_component_set_difference",
    )
    opportunity = PaperAtlasOpportunityHypothesis.create(
        id="opportunity-1",
        source_kind="missing_ablation",
        claim_type="hypothesis",
        status="accepted",
        dossier_id="dossier-paper",
        privacy_scope="public",
        evidence_ids=("ev-a",),
        research_problem_reframe="How much does X contribute?",
        falsifiable_hypothesis="X improves valid-plan rate by at least 5 points.",
        mechanistic_rationale="X filters invalid trajectories.",
        minimum_experiment={
            "steps": ["freeze", "run", "compare"],
            "controls": ["same model"],
            "seeds": [1, 2, 3],
            "evaluation_protocol": "paired bootstrap",
            "decision_threshold": "5 points",
            "metric_id": "valid_plan_rate",
            "threshold": {
                "value": 5,
                "unit": "percentage_points",
                "expected_operator": ">=",
                "disconfirming_operator": "<",
            },
            "mechanism_probe": {
                "mechanism": "invalid_trajectory_filtering",
                "measurement": "invalid trajectories rejected",
                "expected_effect": "rejection mediates the gain",
                "disconfirming_effect": "gain occurs without rejection",
            },
        },
        gap="component X has not been isolated",
        baseline="planner without X",
        candidate="planner with X",
        metric="valid-plan rate",
        metric_id="valid_plan_rate",
        mechanism_id="invalid_trajectory_filtering",
        expected_observation="Gain is at least 5 points.",
        disconfirming_observation="The gain is below 5 points.",
        data="200 public tasks",
        code="seeded harness",
        compute_estimate="under 10 GPU-hours",
        uncertainty=0.4,
        expires_at="2027-01-01T00:00:00Z",
        failure_modes=("leakage",),
        stop_rule="stop after five seeds",
        discovery_method="structural_opportunity_compiler",
    )
    assert novelty.evidence_ids == ("ev-a", "ev-b")
    assert novelty.focal_chunk_ids == ("ev-a",)
    assert novelty.comparison_chunk_ids == ("ev-b",)
    assert opportunity.claim_type == "hypothesis"

    with pytest.raises(ValidationError):
        PaperAtlasOpportunityHypothesis(
            **{
                **opportunity.model_dump(mode="json"),
                "privacy_scope": "restricted",
                "evidence_ids": (),
            }
        )

    with pytest.raises(ValidationError, match="reproducible"):
        PaperAtlasOpportunityHypothesis.create(
            **{
                **opportunity.model_dump(
                    mode="python",
                    exclude={"content_sha256", "minimum_experiment"},
                ),
                "minimum_experiment": {"steps": ["try it"]},
            }
        )

    with pytest.raises(ValidationError, match="focal chunks must be evidence"):
        PaperAtlasNoveltyDelta.create(
            **{
                **novelty.model_dump(
                    mode="python",
                    exclude={"content_sha256", "focal_chunk_ids"},
                ),
                "focal_chunk_ids": ("unbound-chunk",),
            }
        )
