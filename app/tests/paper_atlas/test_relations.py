from __future__ import annotations

from dataclasses import dataclass

import pytest

from getinfo.paper_atlas.relations import RelationMiner


def _evidence(
    evidence_id: str,
    *,
    dossier_id: str = "dossier-paper",
    privacy_scope: str = "public",
    kind: str = "document_chunk",
    paper_ids: tuple[str, ...] = ("paper-a", "paper-b"),
    predicate: str = "",
) -> dict[str, object]:
    return {
        "id": evidence_id,
        "dossier_id": dossier_id,
        "privacy_scope": privacy_scope,
        "kind": kind,
        "authorized": True,
        "paper_ids": list(paper_ids),
        "predicate": predicate,
    }


@dataclass
class _SimilarityPort:
    rows: tuple[dict[str, object], ...]

    def neighbors(
        self,
        focal_id: str,
        corpus: dict[str, object],
    ) -> tuple[dict[str, object], ...]:
        assert focal_id == "paper-a"
        assert corpus["dossier_id"] == "dossier-paper"
        return self.rows


def test_bibliographic_coupling_uses_shared_reference_jaccard() -> None:
    result = RelationMiner().bibliographic_coupling(
        {
            "paper-a": {"r1", "r2"},
            "paper-b": {"r2", "r3"},
        }
    )

    relation = result[("paper-a", "paper-b")]
    assert relation.score == pytest.approx(1 / 3)
    assert relation.claim_type == "computed_relation"
    assert relation.inputs["intersection_count"] == 1
    assert relation.inputs["union_count"] == 3


def test_duplicate_citing_records_do_not_inflate_co_citation() -> None:
    result = RelationMiner().co_citation(
        {
            "paper-a": ["source-1", "source-1", "source-2"],
            "paper-b": ["source-1", "source-1", "source-3"],
        }
    )

    relation = result[("paper-a", "paper-b")]
    assert relation.inputs["shared_citing_count"] == 1
    assert relation.inputs["citing_union_count"] == 3
    assert relation.score == pytest.approx(1 / 3)


def test_semantic_similarity_stays_computed_and_cannot_establish_ancestry() -> None:
    miner = RelationMiner(
        semantic_port=_SimilarityPort(
            (
                {
                    "paper_id": "paper-b",
                    "score": 0.93,
                    "evidence_ids": ["ev-sim"],
                },
            )
        )
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [_evidence("ev-sim")],
    }

    result = miner.mine(corpus, "paper-a")

    assert len(result.relations) == 1
    relation = result.relations[0]
    assert relation.relation == "semantic_neighbor"
    assert relation.claim_type == "computed_relation"
    assert relation.discovery_method == "semantic_similarity_port"
    assert all(item.relation not in {"cites", "extends"} for item in result.relations)


def test_semantic_neighbor_must_resolve_to_canonical_corpus_paper() -> None:
    miner = RelationMiner(
        semantic_port=_SimilarityPort(
            (
                {
                    "paper_id": "paper-unresolved",
                    "score": 0.99,
                    "evidence_ids": ["ev-sim"],
                },
            )
        )
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-sim",
                paper_ids=("paper-a", "paper-unresolved"),
                predicate="semantic_neighbor",
            )
        ],
    }

    result = miner.mine(corpus, "paper-a")

    assert result.relations == ()
    assert "unresolved_semantic_neighbor" in result.candidates[0].blockers


def test_explicit_replication_is_fact_but_similarity_only_is_candidate() -> None:
    miner = RelationMiner(
        semantic_port=_SimilarityPort(
            (
                {
                    "paper_id": "paper-c",
                    "score": 0.97,
                    "evidence_ids": ["ev-sim"],
                },
            )
        )
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b", "paper-c"],
        "evidence": [
            _evidence(
                "ev-replication",
                kind="paper_record",
                predicate="replicates",
            ),
            _evidence(
                "ev-sim",
                paper_ids=("paper-a", "paper-c"),
                predicate="semantic_neighbor",
            ),
        ],
        "explicit_relations": [
            {
                "source_id": "paper-b",
                "target_id": "paper-a",
                "relation": "replicates",
                "evidence_ids": ["ev-replication"],
            }
        ],
    }

    result = miner.mine(corpus, "paper-a")

    replication = next(item for item in result.relations if item.relation == "replicates")
    similarity = next(
        item for item in result.relations if item.relation == "semantic_neighbor"
    )
    assert replication.claim_type == "fact"
    assert replication.status == "accepted"
    assert similarity.claim_type == "computed_relation"
    assert similarity.status == "accepted"


def test_contradictory_benchmark_results_remain_visible() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-a-result",
                paper_ids=("paper-a",),
                predicate="benchmark_disagreement",
            ),
            _evidence(
                "ev-b-result",
                paper_ids=("paper-b",),
                predicate="benchmark_disagreement",
            ),
        ],
        "benchmark_results": [
            {
                "paper_id": "paper-a",
                "benchmark_id": "bench-1",
                "metric": "accuracy",
                "value": 0.82,
                "direction": "higher_is_better",
                "evidence_ids": ["ev-a-result"],
            },
            {
                "paper_id": "paper-b",
                "benchmark_id": "bench-1",
                "metric": "accuracy",
                "value": 0.61,
                "direction": "higher_is_better",
                "evidence_ids": ["ev-b-result"],
            },
        ],
    }

    result = RelationMiner(benchmark_disagreement_threshold=0.15).mine(
        corpus,
        "paper-a",
    )

    disagreement = next(
        item for item in result.relations if item.relation == "benchmark_disagreement"
    )
    assert disagreement.claim_type == "computed_relation"
    assert disagreement.inputs["absolute_difference"] == pytest.approx(0.21)
    assert set(disagreement.evidence_ids) == {"ev-a-result", "ev-b-result"}


def test_code_and_method_dependencies_preserve_fact_vs_computed_boundary() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-code",
                kind="code_repository",
                paper_ids=("paper-a", "repo-a"),
                predicate="implements",
            ),
            _evidence(
                "ev-method",
                predicate="method_dependency",
            ),
        ],
        "code_relations": [
            {
                "paper_id": "paper-a",
                "repository_id": "repo-a",
                "evidence_ids": ["ev-code"],
            }
        ],
        "method_dependencies": [
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "components": ["verifier", "search"],
                "evidence_ids": ["ev-method"],
            }
        ],
    }

    result = RelationMiner().mine(corpus, "paper-a")

    implementation = next(
        item for item in result.relations if item.relation == "implements"
    )
    dependency = next(
        item for item in result.relations if item.relation == "method_dependency"
    )
    assert implementation.claim_type == "fact"
    assert implementation.target_id == "repo-a"
    assert dependency.claim_type == "computed_relation"
    assert dependency.inputs["components"] == ["search", "verifier"]


def test_missing_cross_dossier_and_private_evidence_fail_closed() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-cross",
                dossier_id="other",
                predicate="contradicts",
            ),
            _evidence(
                "ev-private",
                privacy_scope="private",
                predicate="implements",
            ),
        ],
        "explicit_relations": [
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "replicates",
                "evidence_ids": ["ev-missing"],
            },
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "contradicts",
                "evidence_ids": ["ev-cross"],
            },
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "implements",
                "evidence_ids": ["ev-private"],
            },
        ],
    }

    result = RelationMiner().mine(corpus, "paper-a")

    assert result.relations == ()
    assert len(result.candidates) == 3
    blockers = {item.relation: item.blockers for item in result.candidates}
    assert "missing_evidence:ev-missing" in blockers["replicates"]
    assert "cross_dossier_evidence:ev-cross" in blockers["contradicts"]
    assert "privacy_incompatible_evidence:ev-private" in blockers["implements"]


def test_unrelated_evidence_cannot_launder_factual_relation() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            {
                **_evidence("ev-unrelated", predicate="discusses"),
                "paper_ids": ["paper-c", "paper-d"],
            }
        ],
        "explicit_relations": [
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "replicates",
                "evidence_ids": ["ev-unrelated"],
            }
        ],
    }

    result = RelationMiner().mine(corpus, "paper-a")

    assert result.relations == ()
    assert "predicate_mismatch:ev-unrelated" in result.candidates[0].blockers
    assert "factual_relation_not_claim_bound" in result.candidates[0].blockers


def test_unknown_target_or_evidence_privacy_fails_closed() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-unknown-scope",
                privacy_scope="typo-private",
                predicate="replicates",
            )
        ],
        "explicit_relations": [
            {
                "source_id": "paper-a",
                "target_id": "paper-b",
                "relation": "replicates",
                "evidence_ids": ["ev-unknown-scope"],
            }
        ],
    }

    result = RelationMiner().mine(corpus, "paper-a")

    assert result.relations == ()
    assert (
        "unknown_evidence_privacy:ev-unknown-scope"
        in result.candidates[0].blockers
    )
    with pytest.raises(ValueError, match="unknown privacy_scope"):
        RelationMiner().mine({**corpus, "privacy_scope": "publik"}, "paper-a")


def test_relation_result_is_deterministic_across_input_permutation() -> None:
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b", "paper-c"],
        "references": {
            "paper-a": ["r2", "r1"],
            "paper-b": ["r3", "r2"],
            "paper-c": ["r4"],
        },
        "authors": {
            "paper-a": ["Ada", "Bo"],
            "paper-b": ["Bo", "Cy"],
            "paper-c": ["Di"],
        },
        "evidence": [
            _evidence("ev-a"),
            _evidence("ev-b"),
        ],
        "relation_evidence": {
            "bibliographic_coupling:paper-a:paper-b": ["ev-a", "ev-b"],
            "shared_author:paper-a:paper-b": ["ev-a", "ev-b"],
        },
    }
    reversed_corpus = {
        **corpus,
        "paper_ids": list(reversed(corpus["paper_ids"])),
        "references": {
            key: list(reversed(value))
            for key, value in reversed(list(corpus["references"].items()))
        },
        "authors": {
            key: list(reversed(value))
            for key, value in reversed(list(corpus["authors"].items()))
        },
        "evidence": list(reversed(corpus["evidence"])),
    }

    forward = RelationMiner().mine(corpus, "paper-a")
    reverse = RelationMiner().mine(reversed_corpus, "paper-a")

    assert forward.result_sha256 == reverse.result_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")
