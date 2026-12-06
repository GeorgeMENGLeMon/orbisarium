from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.source_manager.manager import SourceManager
from getinfo.sources.models import IdentityEvidence, SourceCandidate
from getinfo.sources.registry import SourceUniverseService
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources


def test_registry_sync_and_source_manager_queries() -> None:
    db = Path("artifacts/runs/test/source-manager.sqlite")
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        sync_sources(conn, "config/sources-registry.yaml")
        sync_people(conn, "config/people-registry.yaml")
        manager = SourceManager(conn)

        sources = manager.list_enabled_sources()
        assert any(src["id"] == "src_x_karpathy" for src in sources)
        all_source_ids = {
            row[0] for row in conn.execute("SELECT id FROM sources").fetchall()
        }
        assert "src_google_cloud_events" in all_source_ids
        assert "src_cloudflare_developers" in all_source_ids
        assert "src_kaiming_he_mit" in all_source_ids
        assert "src_shunyu_yao_homepage" in all_source_ids
        assert "src_richard_sutton_scholar" in all_source_ids

        people_ids = {
            row[0] for row in conn.execute("SELECT id FROM people").fetchall()
        }
        assert "person_kaiming_he" in people_ids
        assert "person_shunyu_yao" in people_ids
        assert "person_richard_sutton" in people_ids

        channels = manager.get_person_channels("person_andrej_karpathy")
        assert any(ch["platform"] == "x" and ch["handle"] == "karpathy" for ch in channels)


def test_source_manager_bridges_governed_v2_universe(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    with sqlite3.connect(database) as conn:
        universe = SourceUniverseService(
            conn,
            dialect="sqlite",
            object_root=tmp_path / "objects",
        )
        manager = SourceManager(conn, governed_universe=universe)
        candidate = SourceCandidate(
            id="source_bridge_candidate",
            display_name="Bridge Candidate",
            source_type="personal_research_blog",
            canonical_url="https://researcher.example/blog",
            identity_evidence=(
                IdentityEvidence(
                    id="homepage",
                    evidence_type="canonical_owner_page",
                    source_url="https://researcher.example/",
                    claim="Homepage links the blog.",
                    confidence=0.95,
                    verified=True,
                    independent=True,
                ),
            ),
        )

        admitted = manager.admit_candidate(candidate)
        governed = manager.list_governed_sources(status=("probation",))
        coverage = manager.governed_coverage()

        assert admitted.id == "source_bridge_candidate"
        assert admitted.lifecycle_status == "probation"
        assert [source.id for source in governed] == ["source_bridge_candidate"]
        assert coverage.source_count == 1


def test_source_manager_does_not_enable_capture_pending_canonical_source(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    with sqlite3.connect(database) as conn:
        universe = SourceUniverseService(
            conn,
            dialect="sqlite",
            object_root=tmp_path / "objects",
        )
        universe.admit(
            SourceCandidate(
                id="source_canonical_pending",
                display_name="Canonical Pending",
                source_type="official_research_blog",
                canonical_url="https://pending.example/research",
                identity_evidence=(
                    IdentityEvidence(
                        id="pending_identity",
                        evidence_type="canonical_owner_page",
                        source_url="https://pending.example/",
                        claim="Canonical ownership.",
                        confidence=0.99,
                        verified=True,
                        independent=True,
                    ),
                ),
            )
        )
        manager = SourceManager(conn, governed_universe=universe)

        assert manager.list_governed_sources() == []
