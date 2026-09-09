from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from getinfo.paper_atlas.integrity import (
    relation_endpoint_input_payload,
)
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperEdge,
    PaperNode,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from getinfo.paper_atlas.relations import RelationMiner
from getinfo.paper_atlas.visual_spec import compile_visual_spec
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    issue_neighbor_relation,
    method_claim,
    model_invocation_provenance,
    opportunity_claim,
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
) -> dict[str, object]:
    return {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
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


def _valid_opportunity() -> dict[str, object]:
    return {
        "opportunity_id": "opportunity-x",
        "source_kind": "missing_ablation",
        "research_problem_reframe": "How much does verifier feedback contribute?",
        "falsifiable_hypothesis": (
            "Verifier feedback improves valid-plan rate by at least 5 percentage points."
        ),
        "mechanistic_rationale": (
            "Verifier feedback removes invalid trajectories before selection."
        ),
        "minimum_experiment": {
            "steps": [
                "freeze 200 held-out tasks",
                "run baseline and candidate over five seeds",
                "compare paired valid-plan rates",
            ],
            "controls": ["same model", "same decoding budget"],
            "seeds": [1, 2, 3, 4, 5],
            "evaluation_protocol": "paired bootstrap confidence interval",
            "decision_threshold": "at least 5 percentage points",
            "metric_id": "valid_plan_rate",
            "threshold": {
                "value": 5,
                "unit": "percentage_points",
                "expected_operator": ">=",
                "disconfirming_operator": "<",
            },
            "mechanism_probe": {
                "mechanism": "invalid_trajectory_filtering",
                "measurement": "invalid trajectories rejected before selection",
                "expected_effect": "rejection mediates valid-plan gain",
                "disconfirming_effect": "gain occurs without changed rejection",
            },
        },
        "baseline": "planner without verifier feedback",
        "candidate": "same planner with verifier feedback",
        "metric": "valid-plan rate",
        "metric_id": "valid_plan_rate",
        "mechanism_id": "invalid_trajectory_filtering",
        "expected_observation": "gain is at least 5 percentage points",
        "disconfirming_observation": "gain is below 5 percentage points",
        "data": "200 public planning tasks",
        "code": "seeded Python evaluation harness",
        "compute_estimate": "under 10 GPU-hours",
        "evidence_ids": ["ev-gap"],
        "uncertainty": 0.4,
        "expires_at": "2027-01-01T00:00:00Z",
        "failure_modes": ["reward leakage", "task contamination"],
        "stop_rule": "stop after five seeds and reject below threshold",
        "gap": "the verifier contribution has not been isolated",
        "generation_provenance": model_invocation_provenance(
            "task3-round2-opportunity"
        ),
    }


def test_method_anatomy_rejects_altered_text_and_annotations_under_same_chunk_id() -> None:
    original = _chunk(
        "chunk-a",
        "paper-a",
        "architecture",
        "Planner and verifier are separate.",
        author_claim="The architecture uses separate modules.",
    )
    harness = AuthorityHarness()
    harness.issue(
        "chunk-a",
        purpose="method_anatomy",
        kind="document_chunk",
        subject_id="paper-a",
        object_id="chunk-a",
        predicate="method_component",
        claim_payload=method_claim(original),
    )
    extractor = MethodAnatomyExtractor(authority=harness.authority)
    first = extractor.extract(
        "paper-a",
        [original],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )
    altered = {
        **original,
        "text": "A fabricated end-to-end architecture.",
        "author_claim": "We introduced the first end-to-end system.",
    }

    second = extractor.extract(
        "paper-a",
        [altered],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert first.components
    assert second.components == ()
    assert "authority_claim_mismatch:chunk-a" in second.blockers
    harness.close()


def test_computed_edge_requires_portable_issuer_bound_relation_receipt() -> None:
    with pytest.raises(ValidationError, match="relation receipt"):
        PaperEdge(
            id="edge-computed",
            source_id="paper-a",
            target_id="paper-b",
            relation="dataset_overlap",
            claim_type="computed_relation",
            confidence=1.0,
            evidence_ids=("ev-a", "ev-b"),
            discovery_method="dataset_overlap_jaccard",
        )


def test_multiple_benchmark_metrics_for_one_pair_remain_independent() -> None:
    harness = AuthorityHarness()
    rows: list[dict[str, object]] = []
    evidence: list[dict[str, object]] = []
    for metric, focal_value, target_value in (
        ("accuracy", 0.90, 0.70),
        ("f1", 0.80, 0.60),
    ):
        for paper_id, value in (
            ("paper-a", focal_value),
            ("paper-b", target_value),
        ):
            evidence_id = f"ev-{paper_id}-{metric}"
            record = {
                "paper_id": paper_id,
                "benchmark_id": "bench-1",
                "metric": metric,
                "value": value,
                "unit": "fraction",
                "direction": "higher_is_better",
            }
            content = relation_endpoint_input_payload(
                paper_id=paper_id,
                predicate="benchmark_disagreement",
                feature="benchmark_result",
                values=[record],
            )
            rows.append({**record, "evidence_ids": [evidence_id]})
            evidence.append(
                _bound_evidence(
                    evidence_id,
                    paper_ids=(paper_id,),
                    predicate="benchmark_disagreement",
                    content=content,
                )
            )
            harness.issue(
                evidence_id,
                purpose="relation",
                kind="benchmark_record",
                subject_id=paper_id,
                object_id=paper_id,
                predicate="benchmark_disagreement",
                claim_payload=content,
            )
    result = RelationMiner(
        authority=harness.authority,
        benchmark_disagreement_threshold=0.1,
    ).mine(
        {
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "paper_ids": ["paper-a", "paper-b"],
            "benchmark_results": rows,
            "evidence": evidence,
        },
        "paper-a",
    )

    findings = [
        item
        for item in result.relations
        if item.relation == "benchmark_disagreement"
    ]
    assert len(findings) == 2
    assert {str(item.inputs["metric"]) for item in findings} == {
        "accuracy",
        "f1",
    }
    assert len({item.receipt_sha256 for item in findings}) == 2
    harness.close()


def test_missing_extraction_stays_unproven_and_survives_persistence() -> None:
    harness = AuthorityHarness()
    focal_id = harness.canonical_paper("focus")
    neighbor_id = harness.canonical_paper("neighbor")
    chunks = [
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
            "Train on supervised trajectories.",
        ),
    ]
    for chunk in chunks:
        harness.issue(
            str(chunk["id"]),
            purpose="method_anatomy",
            kind="document_chunk",
            subject_id=str(chunk["paper_id"]),
            object_id=str(chunk["id"]),
            predicate="method_component",
            claim_payload=method_claim(chunk),
        )
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=neighbor_id,
        receipt_id="novelty-neighbor",
    )
    result = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        [neighbor_id],
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            neighbor_id: relation_receipt_id,
        },
    )

    assert {item.delta_type for item in result.deltas} == {"unproven"}
    assert {
        blocker
        for item in result.deltas
        for blocker in item.blockers
    } >= {
        "missing_comparison_extraction",
        "missing_focal_extraction",
    }
    persisted = result.to_persisted()
    assert {item.delta_type for item in persisted} == {"unproven"}
    assert all(item.claim_type == "hypothesis" for item in persisted)
    harness.close()


def test_opportunity_source_kind_must_match_derived_inference() -> None:
    raw = _valid_opportunity()
    unrelated = opportunity_claim(
        {
            "source_kind": "contradiction",
            "source_observation": "The source reports a contradictory result.",
        }
    )
    harness = AuthorityHarness()
    harness.issue(
        "ev-gap",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-unrelated",
        object_id="opportunity-x",
        predicate="contradiction",
        claim_payload=unrelated,
    )
    result = OpportunityAnalyzer(authority=harness.authority).normalize_opportunity(
        raw,
        evidence=[
            _bound_evidence(
                "ev-gap",
                paper_ids=("paper-unrelated",),
                predicate="missing_ablation",
                content=unrelated,
            )
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert result.status == "rejected"
    assert "predicate_mismatch:ev-gap" in result.blockers
    harness.close()


def test_semantic_falsifiability_rejects_non_complementary_or_mismatched_rules() -> None:
    raw = _valid_opportunity()
    experiment = dict(raw["minimum_experiment"])
    threshold = dict(experiment["threshold"])
    threshold["disconfirming_operator"] = ">="
    experiment["threshold"] = threshold
    experiment["metric_id"] = "latency_ms"
    raw["minimum_experiment"] = experiment
    claim_content = opportunity_claim(raw)
    harness = AuthorityHarness()
    harness.issue(
        "ev-gap",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-x",
        predicate="missing_ablation",
        claim_payload=claim_content,
    )
    result = OpportunityAnalyzer(authority=harness.authority).normalize_opportunity(
        raw,
        evidence=[
            _bound_evidence(
                "ev-gap",
                paper_ids=("paper-focus",),
                predicate="missing_ablation",
                content=claim_content,
            )
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert result.status == "rejected"
    assert {
        "outcome_rules_not_logical_complements",
        "threshold_metric_mismatch",
    }.issubset(result.blockers)
    harness.close()


def test_non_fraction_benchmark_requires_declared_unit_and_scale() -> None:
    rows: list[dict[str, object]] = []
    evidence: list[dict[str, object]] = []
    for paper_id, value in (("paper-a", 20.0), ("paper-b", 10.0)):
        evidence_id = f"ev-{paper_id}"
        content = {
            "paper_id": paper_id,
            "benchmark_id": "bench-latency",
            "metric": "latency",
            "value": value,
            "unit": "",
            "direction": "lower_is_better",
        }
        rows.append({**content, "evidence_ids": [evidence_id]})
        evidence.append(
            _bound_evidence(
                evidence_id,
                paper_ids=(paper_id,),
                predicate="benchmark_disagreement",
                content=content,
            )
        )
    result = RelationMiner(benchmark_disagreement_threshold=0.05).mine(
        {
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "paper_ids": ["paper-a", "paper-b"],
            "benchmark_results": rows,
            "benchmark_metric_specs": {
                "latency": {
                    "unit": "ms",
                    "disagreement_scale": 100.0,
                    "direction": "lower_is_better",
                }
            },
            "evidence": evidence,
        },
        "paper-a",
    )

    assert all(
        item.relation != "benchmark_disagreement"
        for item in result.relations
    )
    assert any(
        "benchmark_unit_missing:bench-latency:latency" in item.blockers
        for item in result.candidates
    )


def test_co_citation_collapses_repost_aliases_to_canonical_source_work() -> None:
    result = RelationMiner().co_citation(
        {
            "paper-a": ["provider-post-1", "provider-post-2"],
            "paper-b": ["provider-post-2"],
        },
        source_aliases={
            "provider-post-1": "canonical-citing-work",
            "provider-post-2": "canonical-citing-work",
        },
    )

    receipt = result[("paper-a", "paper-b")]
    assert receipt.score == pytest.approx(1.0)
    assert receipt.inputs["shared_citing_count"] == 1
    assert receipt.inputs["citing_union_count"] == 1


def _projection_artifact() -> PaperAtlasArtifact:
    nodes = tuple(
        PaperNode(
            id=paper_id,
            label=paper_id,
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(f"ev-{paper_id}",),
            discovery_method="fixture",
        )
        for paper_id in ("paper-focus", "paper-neighbor")
    )
    relations = (
        ("follow-up", "author_stated_follow_up", "fact"),
        ("dataset", "dataset_overlap", "computed_relation"),
        ("benchmark", "benchmark_overlap", "computed_relation"),
        ("method", "method_component_overlap", "computed_relation"),
        ("disagreement", "benchmark_disagreement", "computed_relation"),
        ("negative", "negative_result", "fact"),
    )
    edges = tuple(
        PaperEdge(
            id=edge_id,
            source_id="paper-focus",
            target_id="paper-neighbor",
            relation=relation,
            claim_type=claim_type,
            confidence=1.0,
            evidence_ids=(f"ev-{edge_id}",),
            discovery_method=f"fixture-{edge_id}",
            **(
                {
                    "relation_receipt_id": f"receipt-{edge_id}",
                    "relation_receipt_issuer_id": "fixture-issuer",
                    "relation_receipt_sha256": "a" * 64,
                    "relation_receipt_signature_sha256": "b" * 64,
                    "relation_score": 1.0,
                    "relation_algorithm_version": "fixture-v1",
                    "relation_inputs": {"edge_id": edge_id},
                    "relation_inputs_sha256": _digest(
                        {"edge_id": edge_id}
                    ),
                }
                if claim_type == "computed_relation"
                else {}
            ),
        )
        for edge_id, relation, claim_type in relations
    )
    return PaperAtlasArtifact(
        id="atlas-projection",
        schema_version=1,
        dossier_id="dossier-paper",
        focal_paper_id="paper-focus",
        privacy_scope="public",
        nodes=nodes,
        edges=edges,
        clusters=(),
        taxonomy={},
        layouts={},
        novelty_deltas=(),
        unresolved_gaps=(),
        opportunity_hypotheses=(),
        experiment_paths=(),
        evidence_coverage=1.0,
        build_receipts=(),
        review_receipts=(),
        created_at=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )


def test_new_relation_kinds_reach_their_visual_projections() -> None:
    artifact = _projection_artifact()
    lineage = compile_visual_spec(artifact, "lineage", "paper-focus")
    comparison = compile_visual_spec(artifact, "comparison", "paper-focus")

    assert {edge.relation for edge in lineage.edges} >= {
        "author_stated_follow_up",
    }
    assert {edge.relation for edge in comparison.edges} >= {
        "dataset_overlap",
        "benchmark_overlap",
        "method_component_overlap",
        "benchmark_disagreement",
        "negative_result",
    }


def test_opportunity_hash_sorts_set_like_controls_and_seeds() -> None:
    raw = _valid_opportunity()
    claim_content = opportunity_claim(raw)
    evidence = [
        _bound_evidence(
            "ev-gap",
            paper_ids=("paper-focus",),
            predicate="missing_ablation",
            content=claim_content,
        )
    ]
    reverse = dict(raw)
    experiment = dict(raw["minimum_experiment"])
    experiment["controls"] = list(reversed(experiment["controls"]))
    experiment["seeds"] = list(reversed(experiment["seeds"]))
    reverse["minimum_experiment"] = experiment
    harness = AuthorityHarness()
    harness.issue(
        "ev-gap",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-x",
        predicate="missing_ablation",
        claim_payload=claim_content,
    )
    analyzer = OpportunityAnalyzer(authority=harness.authority)

    forward_result = analyzer.normalize_opportunity(
        raw,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )
    reverse_result = analyzer.normalize_opportunity(
        reverse,
        evidence=list(reversed(evidence)),
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 10, tzinfo=dt.UTC),
    )

    assert forward_result.opportunity_sha256 == reverse_result.opportunity_sha256
    assert (
        forward_result.model_dump(mode="json")
        == reverse_result.model_dump(mode="json")
    )
    harness.close()
