from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.sources.registry import SourceUniverseService
from getinfo.storage.sqlite_capsule import init_sqlite


def test_real_v2_seed_imports_broad_universe_and_people_as_governed_candidates(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )

    receipt = service.seed_from_config(
        repo_root / "config" / "source-universe-v2.yaml",
        repo_root=repo_root,
    )

    sources = service.registry.list_sources()
    by_id = {source.id: source for source in sources}
    profile_count = connection.execute(
        "SELECT COUNT(*) FROM entity_profiles_v2"
    ).fetchone()[0]
    assert receipt["source_candidate_count"] >= 100
    assert receipt["profile_candidate_count"] == 18
    assert len(sources) >= 100
    assert profile_count == 18
    assert by_id["src_openai_research"].lifecycle_status == "canonical_verified"
    assert by_id["src_x_karpathy"].lifecycle_status == "probation"
    assert by_id["src_x_karpathy"].trust_ceiling == "commentary"
    karpathy = service.profile("person_andrej_karpathy")
    assert {"x", "homepage", "google_scholar", "github"} <= set(
        karpathy.channel_types
    )
    assert all(
        source.lifecycle_status != "high_trust_active"
        for source in sources
        if service.registry.count_capture_receipts(source.id) < 3
    )
    assert receipt["duplicate_source_ids"] > 0
    assert receipt["identity_alias_count"] > 0
    assert receipt["failed"] == 0
    connection.close()
