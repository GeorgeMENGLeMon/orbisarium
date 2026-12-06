from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.sources.discovery import discover_candidates
from getinfo.sources.models import (
    DiscoveryBudget,
    EntityRef,
    EvidenceEdge,
    EvidenceGraph,
    IdentityEvidence,
    SourceCandidate,
)
from getinfo.sources.registry import SourceUniverseService
from getinfo.storage.sqlite_capsule import init_sqlite


def test_graph_discovery_uses_only_evidenced_bounded_edges() -> None:
    seed = EntityRef(id="person_seed", entity_type="person", display_name="Seed")
    graph = EvidenceGraph(
        edges=(
            EvidenceEdge(
                source_id="person_seed",
                target=EntityRef(
                    id="person_coauthor",
                    entity_type="person",
                    display_name="Verified Coauthor",
                ),
                edge_type="coauthor",
                evidence_ids=("paper_1",),
                confidence=0.94,
                source_url="https://arxiv.org/abs/2601.00001",
                cost=1,
            ),
            EvidenceEdge(
                source_id="person_seed",
                target=EntityRef(
                    id="lab_talk_host",
                    entity_type="organization",
                    display_name="Seminar Host Lab",
                ),
                edge_type="invited_talk",
                evidence_ids=("talk_page_1",),
                confidence=0.9,
                source_url="https://lab.example/talk",
                cost=1,
            ),
            EvidenceEdge(
                source_id="person_seed",
                target=EntityRef(
                    id="social_like",
                    entity_type="person",
                    display_name="Liked Account",
                ),
                edge_type="liked_post",
                evidence_ids=("like_1",),
                confidence=0.8,
                source_url="https://x.com/example",
                cost=1,
            ),
        )
    )

    candidates = discover_candidates(
        seed,
        graph,
        DiscoveryBudget(max_candidates=2, max_total_cost=2, max_depth=1),
    )

    assert {candidate.entity.id for candidate in candidates} == {
        "person_coauthor",
        "lab_talk_host",
    }
    assert all(candidate.status == "candidate" for candidate in candidates)
    assert all(candidate.evidence_ids for candidate in candidates)
    assert all(candidate.discovery_path[0] == "person_seed" for candidate in candidates)


def test_discovery_budget_prevents_unbounded_expansion() -> None:
    seed = EntityRef(id="paper_seed", entity_type="paper", display_name="Paper")
    graph = EvidenceGraph(
        edges=tuple(
            EvidenceEdge(
                source_id="paper_seed",
                target=EntityRef(
                    id=f"paper_{index}",
                    entity_type="paper",
                    display_name=f"Paper {index}",
                ),
                edge_type="citation",
                evidence_ids=(f"citation_{index}",),
                confidence=0.8,
                source_url=f"https://example.org/paper/{index}",
                cost=1,
            )
            for index in range(10)
        )
    )

    candidates = discover_candidates(
        seed,
        graph,
        DiscoveryBudget(max_candidates=3, max_total_cost=2, max_depth=1),
    )

    assert len(candidates) == 2
    assert sum(candidate.cost for candidate in candidates) <= 2


def test_discovery_can_follow_evidenced_multihop_path_with_depth_bound() -> None:
    seed = EntityRef(id="person_seed", entity_type="person", display_name="Seed")
    graph = EvidenceGraph(
        edges=(
            EvidenceEdge(
                source_id="person_seed",
                target=EntityRef(
                    id="paper_one",
                    entity_type="paper",
                    display_name="Paper One",
                ),
                edge_type="coauthor",
                evidence_ids=("paper_one",),
                confidence=0.9,
                source_url="https://example.org/paper-one",
                cost=1,
            ),
            EvidenceEdge(
                source_id="paper_one",
                target=EntityRef(
                    id="lab_two",
                    entity_type="organization",
                    display_name="Lab Two",
                ),
                edge_type="affiliation",
                evidence_ids=("institution_page",),
                confidence=0.85,
                source_url="https://example.edu/lab-two",
                cost=1,
            ),
            EvidenceEdge(
                source_id="lab_two",
                target=EntityRef(
                    id="paper_too_deep",
                    entity_type="paper",
                    display_name="Too Deep",
                ),
                edge_type="citation",
                evidence_ids=("citation_deep",),
                confidence=0.9,
                source_url="https://example.org/too-deep",
                cost=1,
            ),
        )
    )

    candidates = discover_candidates(
        seed,
        graph,
        DiscoveryBudget(max_candidates=5, max_total_cost=5, max_depth=2),
    )

    assert {candidate.entity.id for candidate in candidates} == {
        "paper_one",
        "lab_two",
    }
    lab = next(candidate for candidate in candidates if candidate.entity.id == "lab_two")
    assert lab.discovery_path == ("person_seed", "paper_one", "lab_two")


def test_service_persists_discovery_as_candidate_not_active(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    seed = EntityRef(id="person_seed", entity_type="person", display_name="Seed")
    graph = EvidenceGraph(
        edges=(
            EvidenceEdge(
                source_id="person_seed",
                target=EntityRef(
                    id="person_candidate",
                    entity_type="person",
                    display_name="Candidate",
                ),
                edge_type="coauthor",
                evidence_ids=("paper_1",),
                confidence=0.9,
                source_url="https://arxiv.org/abs/2601.00001",
                cost=1,
            ),
        )
    )

    candidates = service.discover(
        seed,
        graph,
        DiscoveryBudget(max_candidates=5, max_total_cost=5, max_depth=1),
    )

    assert len(candidates) == 1
    stored = service.registry.list_discovery_candidates(status="candidate")
    assert len(stored) == 1
    assert stored[0].status == "candidate"
    connection.close()


def test_coverage_reports_missing_canonical_channel_and_dimensions(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    service.admit(
        SourceCandidate(
            id="source_x_only_person",
            display_name="Person X",
            source_type="x_account",
            canonical_url="https://x.com/person_x",
            identity_evidence=(
                IdentityEvidence(
                    id="social_bio",
                    evidence_type="self_claimed_social_bio",
                    source_url="https://x.com/person_x",
                    claim="Self-claimed identity.",
                    confidence=0.4,
                    verified=False,
                    independent=False,
                ),
            ),
            parent_entity_id="person_x",
            raw={"priority": "p0", "language": "en", "geography": "global"},
        )
    )

    coverage = service.coverage()

    assert coverage.dimensions["source_type"]["x_account"] == 1
    assert coverage.dimensions["lifecycle_status"]["probation"] == 1
    assert any(
        gap.key == "person_x" and gap.reason == "missing_canonical_channel"
        for gap in coverage.gaps
    )
    connection.close()


def test_coverage_treats_canonical_verified_as_pending_and_accepts_naive_time(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    source = service.admit(
        SourceCandidate(
            id="source_pending_capture",
            display_name="Pending Official Source",
            source_type="official_research_blog",
            canonical_url="https://official.example/research",
            identity_evidence=(
                IdentityEvidence(
                    id="canonical_owner",
                    evidence_type="canonical_owner_page",
                    source_url="https://official.example/",
                    claim="Canonical owner page links this source.",
                    confidence=0.99,
                    verified=True,
                    independent=True,
                ),
            ),
        )
    )
    connection.execute(
        "UPDATE source_universe_sources SET raw_json = json_set(raw_json, "
        "'$.first_capture_at', '2026-07-10T00:00:00', "
        "'$.last_successful_capture_at', '2026-07-10T00:00:00') WHERE id = ?",
        (source.id,),
    )
    connection.commit()

    coverage = service.coverage()

    assert source.lifecycle_status == "canonical_verified"
    assert coverage.active_count == 0
    assert any(
        gap.key == source.id and gap.reason == "source_not_yet_active"
        for gap in coverage.gaps
    )
    connection.close()
