from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.collectors.common import ensure_runtime_source
from getinfo.runtime.source_registry_promotion_smoke import run_source_registry_promotion_smoke
from getinfo.storage.sqlite_capsule import init_sqlite


def _write_proposal(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schemaVersion": 1,
        "status": "proposal",
        "targetType": "source_registry_entries",
        "proposalId": "source_registry_promotion_fixture",
        "requiresHumanApproval": True,
        "activationAllowed": False,
        "productionMutationAllowed": False,
        "candidateEntries": [
            {
                "id": "src_smoke_docs",
                "name": "Smoke Docs",
                "type": "developer_platform",
                "platform": "web",
                "url": "https://example.com/docs",
                "status": "candidate",
                "tier": "p0",
                "collector": "source_coverage",
            },
            {
                "id": "src_smoke_events",
                "name": "Smoke Events",
                "type": "developer_events",
                "platform": "web",
                "url": "https://example.com/events",
                "status": "candidate",
                "tier": "p0",
                "collector": "source_coverage",
            },
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_source_registry_promotion_smoke_targets_candidate_sources(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    db_path = repo / "data" / "runtime.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_smoke_docs",
            name="Smoke Docs",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/docs"},
        )
        ensure_runtime_source(
            conn,
            source_id="src_unrelated",
            name="Unrelated",
            source_type="developer_platform",
            platform="web",
            collector="source_coverage",
            status="candidate",
            tier=1,
            raw={"url": "https://example.com/unrelated"},
        )
        conn.commit()
    proposal_path = _write_proposal(
        repo / "artifacts" / "evolution" / "source-registry-promotions" / "source_registry_promotion_fixture.json"
    )

    result = run_source_registry_promotion_smoke(
        repo_root=repo,
        profile_name="local_dev",
        proposal_path=proposal_path,
        timestamp="2026-06-18T16:00:00+00:00",
        run_id="promotion_smoke_test",
        limit=2,
        execute=False,
        min_sources=1,
    )

    assert result["status"] == "pass"
    assert result["dryRun"] is True
    assert result["checks"]["requires_human_approval"] is True
    assert result["checks"]["activation_not_allowed"] is True
    assert result["sourceIds"] == ["src_smoke_docs", "src_smoke_events"]
    assert result["coverage"]["source_ids"] == ["src_smoke_docs", "src_smoke_events"]
    assert result["coverage"]["source_count"] == 1
    assert result["missingRuntimeSourceIds"] == ["src_smoke_events"]
    assert Path(result["artifactPath"]).exists()


def test_source_registry_promotion_smoke_blocks_without_proposal(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    result = run_source_registry_promotion_smoke(
        repo_root=repo,
        profile_name="local_dev",
        timestamp="2026-06-18T16:00:00+00:00",
        run_id="promotion_smoke_missing",
    )

    assert result["status"] == "blocked"
    assert result["checks"]["proposal_available"] is False
