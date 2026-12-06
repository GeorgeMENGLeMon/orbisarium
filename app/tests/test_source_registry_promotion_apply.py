from __future__ import annotations

import json
from pathlib import Path

from getinfo.runtime.source_registry_promotion_apply import apply_source_registry_promotion


def _write_registry(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_existing",
                        "name": "Existing",
                        "type": "official_blog",
                        "platform": "web",
                        "url": "https://example.com/existing",
                        "status": "probation",
                        "tier": 1,
                        "branch": ["research_labs"],
                        "collector": "official_blog",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def _write_proposal(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "status": "proposal",
                "targetType": "source_registry_entries",
                "proposalId": "source_registry_promotion_apply_fixture",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "candidateEntries": [
                    {
                        "id": "src_existing",
                        "name": "Existing Duplicate",
                        "type": "official_blog",
                        "platform": "web",
                        "url": "https://example.com/existing",
                        "status": "candidate",
                        "tier": "p0",
                        "branches": ["research_intelligence"],
                        "collector": "source_coverage",
                    },
                    {
                        "id": "src_new_docs",
                        "name": "New Docs",
                        "type": "developer_platform",
                        "platform": "web",
                        "url": "https://example.com/docs",
                        "status": "active",
                        "tier": "p0",
                        "branches": ["research_intelligence"],
                        "tags": ["methodology_backfill"],
                        "collector": "source_coverage",
                        "provenance": {"domain_id": "domain_methods"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_source_registry_promotion_apply_dry_run_does_not_modify_registry(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    registry_path = _write_registry(repo / "config" / "sources-registry.yaml")
    proposal_path = _write_proposal(repo / "artifacts" / "evolution" / "source-registry-promotions" / "proposal.json")
    before = registry_path.read_text(encoding="utf-8")

    result = apply_source_registry_promotion(
        repo_root=repo,
        profile_name="local_dev",
        proposal_path=proposal_path,
        approval_note="Approved for candidate source registry smoke only.",
        execute=False,
        timestamp="2026-06-18T17:00:00+00:00",
    )

    assert result["status"] == "pass"
    assert result["execute"] is False
    assert result["applied"] is False
    assert result["candidateEntryCount"] == 1
    assert result["skippedExistingIds"] == ["src_existing"]
    assert result["candidateEntries"][0]["id"] == "src_new_docs"
    assert result["candidateEntries"][0]["status"] == "probation"
    assert registry_path.read_text(encoding="utf-8") == before


def test_source_registry_promotion_apply_requires_approval_for_execute(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    registry_path = _write_registry(repo / "config" / "sources-registry.yaml")
    proposal_path = _write_proposal(repo / "artifacts" / "evolution" / "source-registry-promotions" / "proposal.json")

    result = apply_source_registry_promotion(
        repo_root=repo,
        profile_name="local_dev",
        proposal_path=proposal_path,
        approval_note="yes",
        execute=True,
        timestamp="2026-06-18T17:00:00+00:00",
    )

    data = json.loads(registry_path.read_text(encoding="utf-8"))
    assert result["status"] == "blocked"
    assert result["applied"] is False
    assert len(data["sources"]) == 1


def test_source_registry_promotion_apply_execute_writes_backup_and_candidate_source(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    registry_path = _write_registry(repo / "config" / "sources-registry.yaml")
    proposal_path = _write_proposal(repo / "artifacts" / "evolution" / "source-registry-promotions" / "proposal.json")

    result = apply_source_registry_promotion(
        repo_root=repo,
        profile_name="local_dev",
        proposal_path=proposal_path,
        approval_note="Approved after reviewing source URLs and smoke evidence.",
        execute=True,
        timestamp="2026-06-18T17:00:00+00:00",
    )

    data = json.loads(registry_path.read_text(encoding="utf-8"))
    new_source = next(source for source in data["sources"] if source["id"] == "src_new_docs")
    assert result["status"] == "pass"
    assert result["applied"] is True
    assert Path(result["backupPath"]).exists()
    assert len(data["sources"]) == 2
    assert new_source["status"] == "probation"
    assert new_source["tier"] == 1
    assert new_source["branch"] == ["research_intelligence"]
    assert new_source["raw"]["source_registry_promotion"]["proposal_id"] == "source_registry_promotion_apply_fixture"
