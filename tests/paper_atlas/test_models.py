from __future__ import annotations

import pytest
from pydantic import ValidationError

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasExplanatoryAsset,
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperCluster,
    PaperEdge,
    PaperNode,
    _ImmutableJsonMapping,
    _freeze_json,
    _thaw_json,
)


def test_factual_edge_requires_evidence_and_hypothesis_is_visibly_typed() -> None:
    with pytest.raises(ValueError, match="evidence_ids"):
        PaperEdge(
            id="edge-1",
            source_id="paper-a",
            target_id="paper-b",
            relation="cites",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(),
            discovery_method="reference_parser",
        )

    edge = PaperEdge(
        id="edge-2",
        source_id="paper-a",
        target_id="opportunity-x",
        relation="possible_method_transfer",
        claim_type="hypothesis",
        confidence=0.58,
        evidence_ids=("chunk-9",),
        discovery_method="ai_inference",
    )
    assert edge.visual_style == "dotted"


@pytest.mark.parametrize(
    ("record_type", "kwargs"),
    [
        (
            PaperEdge,
            {
                "id": "edge-blank-evidence",
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "cites",
                "claim_type": "fact",
                "confidence": 1.0,
                "evidence_ids": ("",),
                "discovery_method": "reference_parser",
            },
        ),
        (
            PaperNode,
            {
                "id": "paper-a",
                "label": "Paper A",
                "node_type": "paper",
                "claim_type": "fact",
                "confidence": 1.0,
                "evidence_ids": ("  ",),
                "discovery_method": "metadata_resolver",
            },
        ),
    ],
)
def test_factual_records_reject_blank_evidence_ids(
    record_type: type[PaperEdge] | type[PaperNode],
    kwargs: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="evidence_ids"):
        record_type(**kwargs)


def test_paper_edge_is_immutable() -> None:
    edge = PaperEdge(
        id="edge-1",
        source_id="paper-a",
        target_id="paper-b",
        relation="cites",
        claim_type="fact",
        confidence=1.0,
        evidence_ids=("chunk-1",),
        discovery_method="reference_parser",
    )

    with pytest.raises(ValidationError, match="frozen"):
        edge.confidence = 0.4


def test_paper_edge_supports_author_stated_follow_up_relation() -> None:
    edge = PaperEdge(
        id="follow-up-edge",
        source_id="paper-follow-up",
        target_id="paper-origin",
        relation="author_stated_follow_up",
        claim_type="fact",
        confidence=1.0,
        evidence_ids=("author-statement-1",),
        discovery_method="author_statement_parser",
    )

    assert edge.relation == "author_stated_follow_up"


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_paper_edge_rejects_confidence_outside_unit_interval(
    confidence: float,
) -> None:
    with pytest.raises(ValidationError, match="confidence"):
        PaperEdge(
            id="edge-1",
            source_id="paper-a",
            target_id="paper-b",
            relation="cites",
            claim_type="fact",
            confidence=confidence,
            evidence_ids=("chunk-1",),
            discovery_method="reference_parser",
        )


def test_paper_edge_has_a_positive_record_version() -> None:
    edge = PaperEdge(
        id="edge-1",
        source_id="paper-a",
        target_id="paper-b",
        relation="cites",
        claim_type="fact",
        confidence=1.0,
        evidence_ids=("chunk-1",),
        discovery_method="reference_parser",
    )
    assert edge.version == 1

    with pytest.raises(ValidationError, match="version"):
        PaperEdge(
            id="edge-2",
            source_id="paper-a",
            target_id="paper-b",
            relation="cites",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("chunk-1",),
            discovery_method="reference_parser",
            version=0,
        )


def test_factual_node_requires_evidence_and_opportunity_cannot_be_fact() -> None:
    with pytest.raises(ValueError, match="evidence_ids"):
        PaperNode(
            id="paper-a",
            label="Paper A",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(),
            discovery_method="metadata_resolver",
        )

    with pytest.raises(ValueError, match="opportunity"):
        PaperNode(
            id="opportunity-a",
            label="Transfer Method A",
            node_type="opportunity",
            claim_type="fact",
            confidence=0.6,
            evidence_ids=("chunk-1",),
            discovery_method="ai_inference",
        )


def test_cluster_requires_members_and_is_immutable() -> None:
    with pytest.raises(ValueError, match="member_ids"):
        PaperCluster(
            id="cluster-empty",
            label="Empty Cluster",
            cluster_type="method_family",
            member_ids=(),
            confidence=0.8,
            evidence_ids=("chunk-1",),
            discovery_method="semantic_clustering",
        )

    cluster = PaperCluster(
        id="cluster-1",
        label="World Models",
        cluster_type="method_family",
        member_ids=("paper-a", "paper-b"),
        confidence=0.8,
        evidence_ids=("chunk-1",),
        discovery_method="semantic_clustering",
    )
    with pytest.raises(ValidationError, match="frozen"):
        cluster.label = "Changed"


def _focal_node() -> PaperNode:
    return PaperNode(
        id="paper-a",
        label="Paper A",
        node_type="paper",
        claim_type="fact",
        confidence=1.0,
        evidence_ids=("chunk-1",),
        discovery_method="metadata_resolver",
        entity_id="entity-paper-a",
    )


def _explanatory_asset() -> PaperAtlasExplanatoryAsset:
    return PaperAtlasExplanatoryAsset(
        id="explanation-1",
        asset_type="diagram",
        content_sha256="a" * 64,
        input_evidence_ids=("chunk-1",),
        generator="deterministic_svg",
        created_at="2026-07-10T00:00:00Z",
    )


def _novelty_delta() -> PaperAtlasNoveltyDelta:
    return PaperAtlasNoveltyDelta.create(
        id="delta-1",
        focal_paper_id="paper-a",
        comparison_paper_id="paper-b",
        component_type="architecture",
        delta_type="introduced",
        basis="deterministically_computed",
        confidence=0.8,
        explanation="Paper A introduces the evidence-backed component.",
        dossier_id="dossier-1",
        privacy_scope="private",
        evidence_ids=("chunk-1",),
        focal_chunk_ids=("chunk-1",),
        discovery_method="method_component_set_difference",
    )


def _opportunity_hypothesis() -> PaperAtlasOpportunityHypothesis:
    return PaperAtlasOpportunityHypothesis.create(
        id="opportunity-1",
        source_kind="missing_ablation",
        dossier_id="dossier-1",
        privacy_scope="private",
        evidence_ids=("chunk-1",),
        research_problem_reframe="How much does component X contribute?",
        falsifiable_hypothesis=(
            "X improves held-out accuracy by at least 5 percentage points."
        ),
        mechanistic_rationale="X removes invalid trajectories.",
        minimum_experiment={
            "steps": ["freeze", "run", "compare"],
            "controls": ["same model"],
            "seeds": [1, 2, 3],
            "evaluation_protocol": "paired bootstrap",
            "decision_threshold": "5 percentage points",
            "metric_id": "held_out_accuracy",
            "threshold": {
                "value": 5,
                "unit": "percentage_points",
                "expected_operator": ">=",
                "disconfirming_operator": "<",
            },
            "mechanism_probe": {
                "mechanism": "invalid_trajectory_filtering",
                "measurement": "invalid trajectories rejected",
                "expected_effect": "rejections mediate the gain",
                "disconfirming_effect": "gain occurs without rejections",
            },
        },
        gap="component X has not been isolated",
        baseline="model without X",
        candidate="same model with X",
        metric="held-out accuracy",
        metric_id="held_out_accuracy",
        mechanism_id="invalid_trajectory_filtering",
        expected_observation="Gain is at least 5 percentage points.",
        disconfirming_observation="Gain is below 5 percentage points.",
        data="public held-out benchmark",
        code="seeded evaluation harness",
        compute_estimate="under 5 GPU-hours",
        uncertainty=0.4,
        expires_at="2027-01-01T00:00:00Z",
        failure_modes=("leakage",),
        stop_rule="stop after three seeds",
        discovery_method="structural_opportunity_compiler",
    )


def test_artifact_carries_complete_portable_research_map() -> None:
    artifact = PaperAtlasArtifact(
        id="atlas-1",
        schema_version=1,
        dossier_id="dossier-1",
        focal_paper_id="paper-a",
        privacy_scope="private",
        nodes=(_focal_node(),),
        edges=(),
        clusters=(),
        taxonomy={"field": ["world_models"]},
        layouts={"landscape": {"paper-a": {"x": 0, "y": 0}}},
        novelty_deltas=(_novelty_delta(),),
        unresolved_gaps=({"id": "gap-1"},),
        opportunity_hypotheses=(_opportunity_hypothesis(),),
        experiment_paths=({"id": "experiment-1"},),
        explanatory_assets=(_explanatory_asset(),),
        evidence_coverage=1.0,
        build_receipts=({"id": "build-1", "evidence_ids": ["chunk-1"]},),
        review_receipts=({"id": "review-1", "status": "draft"},),
        created_at="2026-07-10T00:00:00Z",
    )

    assert artifact.model_dump().keys() >= {
        "schema_version",
        "dossier_id",
        "focal_paper_id",
        "nodes",
        "edges",
        "clusters",
        "taxonomy",
        "layouts",
        "novelty_deltas",
        "unresolved_gaps",
        "opportunity_hypotheses",
        "experiment_paths",
        "explanatory_assets",
        "evidence_coverage",
        "build_receipts",
        "review_receipts",
    }
    assert artifact.explanatory_assets[0].artifact_role == "explanation_only"
    assert artifact.explanatory_assets[0].establishes_facts is False


def test_generated_explanation_cannot_be_used_as_a_graph_node() -> None:
    with pytest.raises(ValidationError, match="nodes"):
        PaperAtlasArtifact(
            id="atlas-1",
            schema_version=1,
            dossier_id="dossier-1",
            focal_paper_id="paper-a",
            privacy_scope="private",
            nodes=(_explanatory_asset(),),
            edges=(),
            clusters=(),
            taxonomy={},
            layouts={},
            novelty_deltas=(),
            unresolved_gaps=(),
            opportunity_hypotheses=(),
            experiment_paths=(),
            explanatory_assets=(),
            evidence_coverage=0.0,
            build_receipts=(),
            review_receipts=(),
            created_at="2026-07-10T00:00:00Z",
        )


def test_artifact_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError, match="created_at"):
        PaperAtlasArtifact(
            id="atlas-1",
            schema_version=1,
            dossier_id="dossier-1",
            focal_paper_id="paper-a",
            privacy_scope="private",
            nodes=(_focal_node(),),
            edges=(),
            clusters=(),
            taxonomy={},
            layouts={},
            novelty_deltas=(),
            unresolved_gaps=(),
            opportunity_hypotheses=(),
            experiment_paths=(),
            explanatory_assets=(),
            evidence_coverage=0.0,
            build_receipts=(),
            review_receipts=(),
            created_at="2026-07-10T00:00:00",
        )


@pytest.mark.parametrize(
    "record",
    [
        PaperNode(
            id="paper-properties",
            label="Properties",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("chunk-1",),
            discovery_method="fixture",
            properties={"provenance": {"labels": ["primary"]}},
        ),
        PaperCluster(
            id="cluster-properties",
            label="Properties",
            cluster_type="computed",
            member_ids=("paper-a",),
            confidence=0.7,
            evidence_ids=("chunk-1",),
            discovery_method="fixture",
            properties={"provenance": {"labels": ["computed"]}},
        ),
        PaperAtlasExplanatoryAsset(
            id="asset-properties",
            asset_type="diagram",
            content_sha256="b" * 64,
            input_evidence_ids=("chunk-1",),
            generator="fixture",
            created_at="2026-07-10T00:00:00Z",
            properties={"provenance": {"labels": ["generated"]}},
        ),
    ],
)
def test_record_properties_are_deeply_immutable(record: object) -> None:
    properties = record.properties  # type: ignore[attr-defined]

    with pytest.raises(TypeError):
        properties["provenance"]["source"] = "changed"
    with pytest.raises(TypeError):
        properties["provenance"]["labels"].append("changed")


def test_artifact_nested_payloads_are_defensively_copied_and_immutable() -> None:
    taxonomy = {"field": {"labels": ["world_models"]}}
    layouts = {"landscape": {"paper-a": {"coordinates": [0, 1]}}}
    build_receipts = [{"id": "build-1", "stages": ["extract"]}]
    review_receipts = [{"id": "review-1", "checks": {"passed": ["privacy"]}}]
    artifact = PaperAtlasArtifact(
        id="atlas-immutable",
        schema_version=1,
        dossier_id="dossier-1",
        focal_paper_id="paper-a",
        privacy_scope="private",
        nodes=(_focal_node(),),
        edges=(),
        clusters=(),
        taxonomy=taxonomy,
        layouts=layouts,
        novelty_deltas=(_novelty_delta(),),
        unresolved_gaps=({"id": "gap-1", "questions": ["why"]},),
        opportunity_hypotheses=(_opportunity_hypothesis(),),
        experiment_paths=({"id": "experiment-1", "steps": ["measure"]},),
        explanatory_assets=(),
        evidence_coverage=1.0,
        build_receipts=build_receipts,
        review_receipts=review_receipts,
        created_at="2026-07-10T00:00:00Z",
    )

    taxonomy["field"]["labels"].append("mutated")
    layouts["landscape"]["paper-a"]["coordinates"].append(2)
    build_receipts[0]["stages"].append("mutated")
    review_receipts[0]["checks"]["passed"].append("mutated")

    assert artifact.taxonomy["field"]["labels"] == ["world_models"]
    assert artifact.layouts["landscape"]["paper-a"]["coordinates"] == [0, 1]
    assert artifact.build_receipts[0]["stages"] == ["extract"]
    assert artifact.review_receipts[0]["checks"]["passed"] == ["privacy"]

    with pytest.raises(TypeError):
        artifact.taxonomy["field"]["labels"] = ("changed",)
    with pytest.raises(TypeError):
        artifact.layouts["landscape"]["paper-a"]["x"] = 9
    with pytest.raises(TypeError):
        artifact.build_receipts[0]["id"] = "changed"
    with pytest.raises(TypeError):
        artifact.experiment_paths[0]["steps"].append("changed")


class _CountingKey(str):
    comparisons = 0

    def __eq__(self, other: object) -> bool:
        type(self).comparisons += 1
        return str.__eq__(self, other)

    def __hash__(self) -> int:
        return int(self.rsplit("-", 1)[1])


def test_large_immutable_mapping_lookup_and_serialization_are_linear() -> None:
    size = 1024
    keys = [_CountingKey(f"key-{index}") for index in range(size)]
    mapping = _ImmutableJsonMapping(
        {key: {"value": index} for index, key in enumerate(keys)}
    )

    _CountingKey.comparisons = 0
    assert [mapping[key]["value"] for key in keys] == list(range(size))
    serialized = _thaw_json(mapping)

    assert len(serialized) == size
    assert _CountingKey.comparisons <= size * 4


def test_immutable_json_wrappers_have_consistent_inequality() -> None:
    mapping = _ImmutableJsonMapping({"a": 1})
    sequence = _freeze_json(["a", 1])

    assert mapping == {"a": 1}
    assert not mapping != {"a": 1}
    assert mapping != {"a": 2}
    assert sequence == ["a", 1]
    assert not sequence != ["a", 1]
    assert sequence != ["a", 2]
