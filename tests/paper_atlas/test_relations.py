from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from collections.abc import Mapping

import pytest

from getinfo.paper_atlas.integrity import (
    relation_endpoint_input_payload,
    relation_pair_assertion_payload,
)
from getinfo.paper_atlas.relations import RelationMiner
from tests.paper_atlas.authority_test_support import AuthorityHarness


def _evidence(
    evidence_id: str,
    *,
    dossier_id: str = "dossier-paper",
    privacy_scope: str = "public",
    kind: str = "document_chunk",
    paper_ids: tuple[str, ...] = ("paper-a", "paper-b"),
    predicate: str = "",
    content: Mapping[str, object] | None = None,
) -> dict[str, object]:
    if content is None:
        bound_content = relation_pair_assertion_payload(
            subject_id=paper_ids[0],
            object_id=paper_ids[-1],
            predicate=predicate,
            observation=(
                f"{paper_ids[0]} {predicate} {paper_ids[-1]}."
            ),
        )
    elif content.get("schema"):
        bound_content = dict(content)
    elif content.get("paper_id") and "feature" in content:
        bound_content = relation_endpoint_input_payload(
            paper_id=content["paper_id"],
            predicate=predicate,
            feature=content["feature"],
            values=content.get("values"),
        )
    elif content.get("paper_id"):
        raw_content = dict(content)
        bound_content = relation_endpoint_input_payload(
            paper_id=raw_content["paper_id"],
            predicate=predicate,
            feature="benchmark_result",
            values=[raw_content],
        )
    else:
        bound_content = dict(content)
    return {
        "id": evidence_id,
        "dossier_id": dossier_id,
        "privacy_scope": privacy_scope,
        "kind": kind,
        "authorized": True,
        "paper_ids": list(paper_ids),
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
    harness = AuthorityHarness()
    content = {
        paper_id: relation_endpoint_input_payload(
            paper_id=paper_id,
            predicate="semantic_neighbor",
            feature="semantic_similarity",
            values=["injected_port", 0.93],
        )
        for paper_id in ("paper-a", "paper-b")
    }
    evidence = [
        _evidence(
            evidence_id,
            paper_ids=(paper_id,),
            predicate="semantic_neighbor",
            content=content[paper_id],
        )
        for evidence_id, paper_id in (
            ("ev-sim-a", "paper-a"),
            ("ev-sim-b", "paper-b"),
        )
    ]
    for evidence_id, paper_id in (
        ("ev-sim-a", "paper-a"),
        ("ev-sim-b", "paper-b"),
    ):
        harness.issue(
            evidence_id,
            purpose="relation",
            kind="document_chunk",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="semantic_neighbor",
            claim_payload=content[paper_id],
        )
    miner = RelationMiner(
        authority=harness.authority,
        semantic_port=_SimilarityPort(
            (
                {
                    "paper_id": "paper-b",
                    "score": 0.93,
                    "evidence_ids": ["ev-sim-a", "ev-sim-b"],
                },
            )
        )
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": evidence,
    }

    result = miner.mine(corpus, "paper-a")

    assert len(result.relations) == 1
    relation = result.relations[0]
    assert relation.relation == "semantic_neighbor"
    assert relation.claim_type == "computed_relation"
    assert relation.discovery_method == "semantic_similarity_port"
    assert all(item.relation not in {"cites", "extends"} for item in result.relations)
    harness.close()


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
                content={
                    "paper_ids": ["paper-a", "paper-unresolved"],
                    "feature": "semantic_similarity",
                    "values": ["injected_port", 0.99],
                },
            )
        ],
    }

    result = miner.mine(corpus, "paper-a")

    assert result.relations == ()
    assert "unresolved_semantic_neighbor" in result.candidates[0].blockers


def test_explicit_replication_is_fact_but_similarity_only_is_candidate() -> None:
    harness = AuthorityHarness()
    semantic_content = {
        paper_id: relation_endpoint_input_payload(
            paper_id=paper_id,
            predicate="semantic_neighbor",
            feature="semantic_similarity",
            values=["injected_port", 0.97],
        )
        for paper_id in ("paper-a", "paper-c")
    }
    replication_evidence = _evidence(
        "ev-replication",
        kind="paper_record",
        paper_ids=("paper-b", "paper-a"),
        predicate="replicates",
    )
    semantic_evidence = [
        _evidence(
            evidence_id,
            paper_ids=(paper_id,),
            predicate="semantic_neighbor",
            content=semantic_content[paper_id],
        )
        for evidence_id, paper_id in (
            ("ev-sim-a", "paper-a"),
            ("ev-sim-c", "paper-c"),
        )
    ]
    harness.issue(
        "ev-replication",
        purpose="relation",
        kind="paper_record",
        subject_id="paper-b",
        object_id="paper-a",
        predicate="replicates",
        claim_payload=replication_evidence["content"],
    )
    for evidence_id, paper_id in (
        ("ev-sim-a", "paper-a"),
        ("ev-sim-c", "paper-c"),
    ):
        harness.issue(
            evidence_id,
            purpose="relation",
            kind="document_chunk",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="semantic_neighbor",
            claim_payload=semantic_content[paper_id],
        )
    miner = RelationMiner(
        authority=harness.authority,
        semantic_port=_SimilarityPort(
            (
                {
                    "paper_id": "paper-c",
                    "score": 0.97,
                    "evidence_ids": ["ev-sim-a", "ev-sim-c"],
                },
            )
        )
    )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b", "paper-c"],
        "evidence": [replication_evidence, *semantic_evidence],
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
    harness.close()


def test_contradictory_benchmark_results_remain_visible() -> None:
    harness = AuthorityHarness()
    a_record = {
        "paper_id": "paper-a",
        "benchmark_id": "bench-1",
        "metric": "accuracy",
        "value": 0.82,
        "unit": "fraction",
        "direction": "higher_is_better",
    }
    b_record = {
        "paper_id": "paper-b",
        "benchmark_id": "bench-1",
        "metric": "accuracy",
        "value": 0.61,
        "unit": "fraction",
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
    for evidence_id, paper_id, content in (
        ("ev-a-result", "paper-a", a_content),
        ("ev-b-result", "paper-b", b_content),
    ):
        harness.issue(
            evidence_id,
            purpose="relation",
            kind="benchmark_record",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="benchmark_disagreement",
            claim_payload=content,
        )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [
            _evidence(
                "ev-a-result",
                paper_ids=("paper-a",),
                predicate="benchmark_disagreement",
                content=a_content,
            ),
            _evidence(
                "ev-b-result",
                paper_ids=("paper-b",),
                predicate="benchmark_disagreement",
                content=b_content,
            ),
        ],
        "benchmark_results": [
            {
                **a_record,
                "evidence_ids": ["ev-a-result"],
            },
            {
                **b_record,
                "evidence_ids": ["ev-b-result"],
            },
        ],
    }

    result = RelationMiner(
        authority=harness.authority,
        benchmark_disagreement_threshold=0.15,
    ).mine(
        corpus,
        "paper-a",
    )

    disagreement = next(
        item for item in result.relations if item.relation == "benchmark_disagreement"
    )
    assert disagreement.claim_type == "computed_relation"
    assert disagreement.inputs["absolute_difference"] == pytest.approx(0.21)
    assert set(disagreement.evidence_ids) == {"ev-a-result", "ev-b-result"}
    harness.close()


def test_code_and_method_dependencies_preserve_fact_vs_computed_boundary() -> None:
    harness = AuthorityHarness()
    code_evidence = _evidence(
        "ev-code",
        kind="code_repository",
        paper_ids=("paper-a", "repo-a"),
        predicate="implements",
    )
    method_content = {
        paper_id: relation_endpoint_input_payload(
            paper_id=paper_id,
            predicate="method_dependency",
            feature="method_dependency",
            values=["search", "verifier"],
        )
        for paper_id in ("paper-a", "paper-b")
    }
    method_evidence = [
        _evidence(
            evidence_id,
            paper_ids=(paper_id,),
            predicate="method_dependency",
            content=method_content[paper_id],
        )
        for evidence_id, paper_id in (
            ("ev-method-a", "paper-a"),
            ("ev-method-b", "paper-b"),
        )
    ]
    harness.issue(
        "ev-code",
        purpose="relation",
        kind="code_repository",
        subject_id="paper-a",
        object_id="repo-a",
        predicate="implements",
        claim_payload=code_evidence["content"],
    )
    for evidence_id, paper_id in (
        ("ev-method-a", "paper-a"),
        ("ev-method-b", "paper-b"),
    ):
        harness.issue(
            evidence_id,
            purpose="relation",
            kind="document_chunk",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="method_dependency",
            claim_payload=method_content[paper_id],
        )
    corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": ["paper-a", "paper-b"],
        "evidence": [code_evidence, *method_evidence],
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
                "evidence_ids": ["ev-method-a", "ev-method-b"],
            }
        ],
    }

    result = RelationMiner(authority=harness.authority).mine(corpus, "paper-a")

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
    harness.close()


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
            _evidence(
                "ev-ref-a",
                paper_ids=("paper-a",),
                predicate="bibliographic_coupling",
                content={
                    "paper_id": "paper-a",
                    "feature": "references",
                    "values": ["r1", "r2"],
                },
            ),
            _evidence(
                "ev-ref-b",
                paper_ids=("paper-b",),
                predicate="bibliographic_coupling",
                content={
                    "paper_id": "paper-b",
                    "feature": "references",
                    "values": ["r2", "r3"],
                },
            ),
            _evidence(
                "ev-author-a",
                paper_ids=("paper-a",),
                predicate="shared_author",
                content={
                    "paper_id": "paper-a",
                    "feature": "authors",
                    "values": ["Ada", "Bo"],
                },
            ),
            _evidence(
                "ev-author-b",
                paper_ids=("paper-b",),
                predicate="shared_author",
                content={
                    "paper_id": "paper-b",
                    "feature": "authors",
                    "values": ["Bo", "Cy"],
                },
            ),
        ],
        "relation_evidence": {
            "bibliographic_coupling:paper-a:paper-b": [
                "ev-ref-a",
                "ev-ref-b",
            ],
            "shared_author:paper-a:paper-b": [
                "ev-author-a",
                "ev-author-b",
            ],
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
