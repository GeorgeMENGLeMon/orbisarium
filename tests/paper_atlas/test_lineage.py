from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.paper_atlas.lineage import (
    LineageBuilder,
    lineage_claim_sha256,
)
from getinfo.paper_atlas.models import PaperEdge
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    store_test_receipts,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _fixture() -> dict[str, object]:
    fixture = json.loads((FIXTURES / "reference_graph.json").read_text())
    relations_by_evidence = {
        evidence_id: relation
        for relation in fixture["relations"]
        for evidence_id in relation["evidence_ids"]
    }
    for receipt in fixture["evidence"]:
        relation = relations_by_evidence[receipt["id"]]
        receipt["claim_sha256"] = lineage_claim_sha256(
            dossier_id=receipt["dossier_id"],
            privacy_scope=receipt["privacy_scope"],
            subject_id=receipt["subject_id"],
            object_id=receipt["object_id"],
            predicate=receipt["predicate"],
            source_span=receipt["source_span"],
            direction_policy=receipt.get("direction_policy"),
        )
    return fixture


def _receipt(
    evidence_id: str,
    source_id: str,
    target_id: str,
    relation: str,
    **overrides: object,
) -> dict[str, object]:
    value: dict[str, object] = {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "source_document",
        "authorized": True,
        "authorization_scope": "lineage",
        "subject_id": source_id,
        "object_id": target_id,
        "predicate": relation,
        "source_span": f"span:{evidence_id}",
    }
    value.update(overrides)
    value.setdefault(
        "claim_sha256",
        lineage_claim_sha256(
            dossier_id=str(value["dossier_id"]),
            privacy_scope=str(value["privacy_scope"]),
            subject_id=str(value["subject_id"]),
            object_id=str(value["object_id"]),
            predicate=str(value["predicate"]),
            source_span=str(value["source_span"]),
            direction_policy=(
                str(value["direction_policy"])
                if value.get("direction_policy")
                else None
            ),
        ),
    )
    return value


def _build(
    focal_paper_id: str,
    papers: object,
    relations: object,
    evidence: object,
    *,
    dossier_id: str,
    privacy_scope: str,
):
    receipts = list(evidence)
    harness = AuthorityHarness()
    try:
        store_test_receipts(harness.authority, receipts)
        return LineageBuilder().build(
            focal_paper_id,
            papers,
            relations,
            harness.authority,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
        )
    finally:
        harness.close()


def test_reference_chain_builds_shortest_paths_and_multiple_parents() -> None:
    fixture = _fixture()

    result = _build(
        "paper-focus",
        fixture["papers"],
        fixture["relations"],
        fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.ancestor_ids == (
        "paper-parent-a",
        "paper-parent-b",
        "paper-root",
    )
    assert result.descendant_ids == ("paper-later",)
    paths = {item.paper_id: item.paper_ids for item in result.paths}
    assert paths["paper-root"] == (
        "paper-focus",
        "paper-parent-a",
        "paper-root",
    )
    assert {edge.target_id for edge in result.factual_edges if edge.source_id == "paper-focus"} == {
        "paper-parent-a",
        "paper-parent-b",
    }


def test_later_paper_cannot_become_unmarked_ancestor() -> None:
    fixture = _fixture()
    fixture["relations"].append(
        {
            "relation_id": "bad-later-ancestor",
            "source_id": "paper-focus",
            "target_id": "paper-later",
            "relation": "cites",
            "evidence_ids": ["ev-later-focus"],
        }
    )

    result = _build(
        "paper-focus",
        fixture["papers"],
        fixture["relations"],
        fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert "paper-later" not in result.ancestor_ids
    assert any(
        item.relation_id == "bad-later-ancestor"
        and "temporal_direction_violation" in item.reasons
        for item in result.candidate_edges
    )


def test_cycle_is_visible_as_conflicting_lineage() -> None:
    fixture = _fixture()
    fixture["relations"].append(
        {
            "relation_id": "cycle-root-focus",
            "source_id": "paper-root",
            "target_id": "paper-focus",
            "relation": "method_dependency",
            "evidence_ids": ["ev-a-root"],
            "direction_status": "explicit_retroactive_dependency",
        }
    )
    fixture["evidence"].append(
        _receipt(
            "ev-cycle",
            "paper-root",
            "paper-focus",
            "method_dependency",
            kind="author_statement",
            direction_policy="retroactive_method_dependency",
        )
    )
    fixture["relations"][-1]["evidence_ids"] = ["ev-cycle"]

    result = _build(
        "paper-focus",
        fixture["papers"],
        fixture["relations"],
        fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.conflicts
    assert result.conflicts[0].kind == "conflicting_lineage"
    assert "cycle-root-focus" in result.conflicts[0].relation_ids


def test_missing_generated_cross_dossier_and_private_evidence_are_not_factual() -> None:
    papers = [
        {"paper_id": "focus", "publication_date": "2024-01-01"},
        {"paper_id": "parent", "publication_date": "2023-01-01"},
    ]
    relations = [
        {
            "relation_id": "missing",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "cites",
            "evidence_ids": ["ev-missing"],
        },
        {
            "relation_id": "generated",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "cites",
            "evidence_ids": ["ev-generated"],
        },
        {
            "relation_id": "cross",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "cites",
            "evidence_ids": ["ev-cross"],
        },
        {
            "relation_id": "private",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "cites",
            "evidence_ids": ["ev-private"],
        },
    ]
    evidence = [
        _receipt(
            "ev-generated",
            "focus",
            "parent",
            "cites",
            kind="generated_asset",
        ),
        _receipt(
            "ev-cross",
            "focus",
            "parent",
            "cites",
            dossier_id="other",
        ),
        _receipt(
            "ev-private",
            "focus",
            "parent",
            "cites",
            privacy_scope="private",
        ),
    ]

    result = _build(
        "focus",
        papers,
        relations,
        evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.factual_edges == ()
    assert {item.relation_id for item in result.candidate_edges} == {
        "missing",
        "generated",
        "cross",
        "private",
    }


def test_lineage_receipt_without_claim_hash_cannot_establish_fact() -> None:
    papers = [
        {"paper_id": "focus", "publication_date": "2024-01-01"},
        {"paper_id": "parent", "publication_date": "2023-01-01"},
    ]
    receipt = _receipt("ev-missing-claim", "focus", "parent", "cites")
    receipt.pop("claim_sha256")
    receipt["claim_payload_sha256"] = ""
    receipt["claim_sha256"] = ""

    result = _build(
        "focus",
        papers,
        [
            {
                "relation_id": "missing-claim",
                "source_id": "focus",
                "target_id": "parent",
                "relation": "cites",
                "evidence_ids": ["ev-missing-claim"],
            }
        ],
        [receipt],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.factual_edges == ()
    assert (
        "evidence_claim_hash_invalid:ev-missing-claim"
        in result.candidate_edges[0].reasons
    )


def test_lineage_result_is_deterministic_across_input_order() -> None:
    fixture = _fixture()
    forward = _build(
        "paper-focus",
        fixture["papers"],
        fixture["relations"],
        fixture["evidence"],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )
    reverse = _build(
        "paper-focus",
        list(reversed(fixture["papers"])),
        list(reversed(fixture["relations"])),
        list(reversed(fixture["evidence"])),
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert forward.result_sha256 == reverse.result_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")


def test_unknown_evidence_kind_or_relation_cannot_establish_lineage() -> None:
    result = _build(
        "focus",
        [
            {"paper_id": "focus", "publication_date": "2024-01-01"},
            {"paper_id": "parent", "publication_date": "2023-01-01"},
        ],
        [
            {
                "relation_id": "unknown-kind",
                "source_id": "focus",
                "target_id": "parent",
                "relation": "cites",
                "evidence_ids": ["ev-unknown"],
            },
            {
                "relation_id": "unknown-relation",
                "source_id": "focus",
                "target_id": "parent",
                "relation": "looks_similar",
                "evidence_ids": ["ev-valid"],
            },
        ],
        [
            _receipt(
                "ev-unknown",
                "focus",
                "parent",
                "cites",
                kind="unknown_source_kind",
            ),
            _receipt(
                "ev-valid",
                "focus",
                "parent",
                "looks_similar",
            ),
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.factual_edges == ()
    blockers = {
        item.relation_id: item.reasons
        for item in result.candidate_edges
    }
    assert "unverified_evidence_kind:ev-unknown" in blockers["unknown-kind"]
    assert "unsupported_lineage_relation" in blockers["unknown-relation"]


def test_unrelated_evidence_cannot_establish_lineage() -> None:
    result = _build(
        "focus",
        [
            {"paper_id": "focus", "publication_date": "2024-01-01"},
            {"paper_id": "parent", "publication_date": "2023-01-01"},
        ],
        [
            {
                "relation_id": "invented",
                "source_id": "focus",
                "target_id": "parent",
                "relation": "cites",
                "evidence_ids": ["ev-unrelated"],
            }
        ],
        [
            _receipt(
                "ev-unrelated",
                "different-paper",
                "another-paper",
                "discusses",
            )
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.factual_edges == ()
    reasons = result.candidate_edges[0].reasons
    assert "evidence_subject_mismatch:ev-unrelated" in reasons
    assert "evidence_object_mismatch:ev-unrelated" in reasons
    assert "evidence_predicate_mismatch:ev-unrelated" in reasons


def test_duplicate_evidence_or_relation_ids_are_rejected_in_any_order() -> None:
    papers = [
        {"paper_id": "focus", "publication_date": "2024-01-01"},
        {"paper_id": "parent", "publication_date": "2023-01-01"},
    ]
    relation = {
        "relation_id": "dup-rel",
        "source_id": "focus",
        "target_id": "parent",
        "relation": "cites",
        "evidence_ids": ["dup"],
    }
    good = _receipt("dup", "focus", "parent", "cites")
    bad = _receipt(
        "dup",
        "focus",
        "parent",
        "cites",
        kind="generated_asset",
        authorized=False,
    )

    for evidence in ([good, bad], [bad, good]):
        with pytest.raises(ValueError, match="duplicate evidence id"):
            _build(
                "focus",
                papers,
                [relation],
                evidence,
                dossier_id="dossier-paper",
                privacy_scope="public",
            )

    duplicate_relations = [
        relation,
        {
            **relation,
            "relation": "extends",
            "evidence_ids": ["other"],
        },
    ]
    with pytest.raises(ValueError, match="duplicate relation id"):
        _build(
            "focus",
            papers,
            duplicate_relations,
            [
                good,
                _receipt("other", "focus", "parent", "extends"),
            ],
            dossier_id="dossier-paper",
            privacy_scope="public",
        )


def test_duplicate_semantic_lineage_edge_is_rejected_before_persistence() -> None:
    papers = [
        {"paper_id": "focus", "publication_date": "2024-01-01"},
        {"paper_id": "parent", "publication_date": "2023-01-01"},
    ]
    relations = [
        {
            "relation_id": "first-id",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "extends",
            "evidence_ids": ["ev-first"],
            "discovery_method": "explicit_relation_record",
        },
        {
            "relation_id": "second-id",
            "source_id": "focus",
            "target_id": "parent",
            "relation": "extends",
            "evidence_ids": ["ev-second"],
            "discovery_method": "explicit_relation_record",
        },
    ]

    with pytest.raises(ValueError, match="duplicate semantic lineage edge"):
        _build(
            "focus",
            papers,
            relations,
            [
                _receipt("ev-first", "focus", "parent", "extends"),
                _receipt("ev-second", "focus", "parent", "extends"),
            ],
            dossier_id="dossier-paper",
            privacy_scope="public",
        )


def test_author_stated_follow_up_converts_to_authoritative_paper_edge() -> None:
    result = _build(
        "focus",
        [
            {"paper_id": "focus", "publication_date": "2024-01-01"},
            {"paper_id": "follow-up", "publication_date": "2025-01-01"},
        ],
        [
            {
                "relation_id": "author-follow-up",
                "source_id": "follow-up",
                "target_id": "focus",
                "relation": "author_stated_follow_up",
                "evidence_ids": ["ev-follow-up"],
                "discovery_method": "author_statement_parser",
            }
        ],
        [
            _receipt(
                "ev-follow-up",
                "follow-up",
                "focus",
                "author_stated_follow_up",
                kind="author_statement",
            )
        ],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    edge = result.factual_edges[0].to_paper_edge()

    assert isinstance(edge, PaperEdge)
    assert edge.id == "author-follow-up"
    assert edge.relation == "author_stated_follow_up"
    assert edge.discovery_method == "author_statement_parser"


def test_unknown_privacy_scope_fails_closed() -> None:
    with pytest.raises(ValueError, match="unknown privacy scope"):
        _build(
            "focus",
            [
                {"paper_id": "focus", "publication_date": "2024-01-01"},
                {"paper_id": "parent", "publication_date": "2023-01-01"},
            ],
            [
                {
                    "relation_id": "rel",
                    "source_id": "focus",
                    "target_id": "parent",
                    "relation": "cites",
                    "evidence_ids": ["ev"],
                }
            ],
            [_receipt("ev", "focus", "parent", "cites")],
            dossier_id="dossier-paper",
            privacy_scope="publci",
        )


def test_future_citation_is_always_blocked_but_evidence_bound_method_policy_is_allowed() -> None:
    papers = [
        {"paper_id": "old", "publication_date": "2020-01-01"},
        {"paper_id": "future", "publication_date": "2030-01-01"},
    ]
    relations = [
        {
            "relation_id": "time-travel-cite",
            "source_id": "old",
            "target_id": "future",
            "relation": "cites",
            "evidence_ids": ["ev-cite"],
            "direction_status": "explicit_retroactive_dependency",
        },
        {
            "relation_id": "retroactive-method",
            "source_id": "old",
            "target_id": "future",
            "relation": "method_dependency",
            "evidence_ids": ["ev-method"],
            "direction_status": "explicit_retroactive_dependency",
        },
    ]
    evidence = [
        _receipt(
            "ev-cite",
            "old",
            "future",
            "cites",
            direction_policy="retroactive_method_dependency",
        ),
        _receipt(
            "ev-method",
            "old",
            "future",
            "method_dependency",
            kind="author_statement",
            direction_policy="retroactive_method_dependency",
        ),
    ]

    result = _build(
        "old",
        papers,
        relations,
        evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert {edge.relation_id for edge in result.factual_edges} == {
        "retroactive-method"
    }
    blockers = {
        item.relation_id: item.reasons
        for item in result.candidate_edges
    }
    assert "temporal_direction_violation" in blockers["time-travel-cite"]


def test_retroactive_method_dependency_requires_bound_policy_receipt() -> None:
    result = _build(
        "old",
        [
            {"paper_id": "old", "publication_date": "2020-01-01"},
            {"paper_id": "future", "publication_date": "2030-01-01"},
        ],
        [
            {
                "relation_id": "method",
                "source_id": "old",
                "target_id": "future",
                "relation": "method_dependency",
                "evidence_ids": ["ev"],
                "direction_status": "explicit_retroactive_dependency",
            }
        ],
        [_receipt("ev", "old", "future", "method_dependency")],
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert result.factual_edges == ()
    assert "retroactive_policy_evidence_missing" in result.candidate_edges[0].reasons


def test_long_lineage_uses_iterative_scc_and_paths() -> None:
    count = 1200
    papers = [
        {
            "paper_id": f"p{index:04d}",
            "publication_date": f"{2000 + index // 100:04d}-01-01",
        }
        for index in range(count)
    ]
    relations = []
    evidence = []
    for index in range(count - 1):
        source_id = f"p{index + 1:04d}"
        target_id = f"p{index:04d}"
        evidence_id = f"ev-{index:04d}"
        relations.append(
            {
                "relation_id": f"rel-{index:04d}",
                "source_id": source_id,
                "target_id": target_id,
                "relation": "cites",
                "evidence_ids": [evidence_id],
            }
        )
        evidence.append(
            _receipt(
                evidence_id,
                source_id,
                target_id,
                "cites",
            )
        )

    result = _build(
        f"p{count - 1:04d}",
        papers,
        relations,
        evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert len(result.ancestor_ids) == count - 1
    assert result.ancestor_ids[0] == "p0000"
    assert result.conflicts == ()
