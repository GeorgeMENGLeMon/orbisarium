from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

from getinfo.runtime.expert_corpus_activation import (
    run_expert_corpus_activation,
    run_expert_corpus_audit,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def _copy_configs(repo: Path) -> None:
    source_repo = Path(__file__).resolve().parents[1]
    (repo / "config").mkdir(parents=True)
    for name in ("expert-lens-profiles.yaml", "people-registry.yaml", "sources-registry.yaml"):
        shutil.copy(source_repo / "config" / name, repo / "config" / name)


def test_expert_corpus_activation_seeds_corpus_signatures_and_backfill_tasks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _copy_configs(repo)

    result = run_expert_corpus_activation(
        repo_root=repo,
        profile_name="local_dev",
        timestamp="2026-06-17T00:10:00+00:00",
        run_id="expert_corpus_activation_test",
    )

    assert result["status"] == "pass"
    assert result["checks"]["profiles_loaded"] is True
    assert result["checks"]["people_synced"] is True
    assert result["checks"]["source_channels_synced"] is True
    assert result["checks"]["corpus_documents_seeded"] is True
    assert result["checks"]["idea_signatures_seeded"] is True
    assert result["checks"]["backfill_tasks_queued"] is True
    assert result["checks"]["missing_registry_entries_absent"] is True
    assert result["checks"]["operator_coverage_audited"] is True
    assert result["checks"]["operator_coverage_passed"] is True
    assert result["summary"]["profileCount"] == 8
    assert result["summary"]["backfillTaskCount"] == 8
    assert result["summary"]["corpusDocumentCount"] >= 16
    assert result["summary"]["ideaSignatureCount"] >= 8
    assert result["summary"]["operatorCoveragePassCount"] == 8
    assert result["summary"]["operatorCoverageFailCount"] == 0
    assert result["operatorCoverage"]["status"] == "pass"

    repeated = run_expert_corpus_activation(
        repo_root=repo,
        profile_name="local_dev",
        timestamp="2026-06-17T00:20:00+00:00",
        run_id="expert_corpus_activation_test_repeat",
    )
    assert repeated["status"] == "pass"
    assert repeated["summary"]["backfillTaskCount"] == 8
    assert repeated["summary"]["corpusDocumentCount"] == result["summary"]["corpusDocumentCount"]
    assert repeated["summary"]["ideaSignatureCount"] == result["summary"]["ideaSignatureCount"]

    artifact_path = Path(str(result["artifactPath"]))
    assert artifact_path.exists()
    persisted = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["operatorCoverage"]["summary"]["lensPassCount"] == 8
    assert Path(persisted["runArtifactDir"], "expert-corpus-activation.json").exists()

    with sqlite3.connect(result["runtimeStateDb"]) as conn:
        conn.row_factory = sqlite3.Row
        corpus_count = conn.execute("SELECT COUNT(*) FROM expert_corpus_documents").fetchone()[0]
        signature_count = conn.execute("SELECT COUNT(*) FROM expert_idea_signatures").fetchone()[0]
        task_rows = conn.execute(
            """
            SELECT task_type, status, priority, task_json
            FROM exploration_tasks
            WHERE task_type='expert_corpus_backfill'
            ORDER BY id
            """
        ).fetchall()
        source_rows = conn.execute("SELECT COUNT(*) FROM sources WHERE parent_person_id IS NOT NULL").fetchone()[0]
        channel_rows = conn.execute("SELECT COUNT(*) FROM person_channels").fetchone()[0]

    assert corpus_count >= 16
    assert signature_count >= 8
    assert source_rows >= 16
    assert channel_rows >= 8
    assert len(task_rows) == 8
    assert {row["status"] for row in task_rows} == {"queued"}
    task_payloads = [json.loads(row["task_json"]) for row in task_rows]
    karpathy_payload = next(
        item for item in task_payloads if item["lens_id"] == "minimal_builder_systems_lens"
    )
    autoresearch_source = next(
        item
        for item in karpathy_payload["source_records"]
        if item["id"] == "src_karpathy_autoresearch"
    )
    assert autoresearch_source["local_capture_member"] == "autoresearch-master/README.md"
    assert len(autoresearch_source["local_capture_sha256"]) == 64
    payload = json.loads(task_rows[0]["task_json"])
    assert payload["generated_by"] == "expert_corpus.activate"
    assert payload["origin_run_id"] == "expert_corpus_activation_test_repeat"
    assert "brave_web" in payload["provider_hints"]
    assert "Do not impersonate the source person." in payload["non_goals"]
    assert payload["allow_noncritical_gaps"] is True
    assert payload["minimum_independent_sources"] == 3
    assert payload["minimum_verified_source_families"] == 2
    assert payload["bootstrap_acceptance"] == {
        "method_documents_min": 3,
        "method_source_types_min": 2,
        "primary_documents_min": 1,
        "contrasting_documents_min": 1,
    }
    assert "complete biography" in payload["non_goals"][-1].lower()


def test_expert_corpus_activation_filters_lenses_and_embeds_identity_scope(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _copy_configs(repo)

    result = run_expert_corpus_activation(
        repo_root=repo,
        profile_name="local_dev",
        lens_ids=["agent_trajectory_react_lens"],
        timestamp="2026-06-17T01:10:00+00:00",
        run_id="expert_corpus_activation_filtered_test",
    )

    assert result["status"] == "pass"
    assert result["summary"]["profileCount"] == 1
    assert result["summary"]["requestedLensIds"] == ["agent_trajectory_react_lens"]
    assert result["summary"]["backfillTaskCount"] == 1
    assert [item["lensId"] for item in result["activatedLenses"]] == [
        "agent_trajectory_react_lens"
    ]

    with sqlite3.connect(result["runtimeStateDb"]) as conn:
        row = conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE task_type='expert_corpus_backfill'"
        ).fetchone()

    payload = json.loads(row[0])
    assert payload["person_identity"]["canonical_name"] == "Shunyu Yao"
    assert set(payload["person_identity"]["rejected_domains"]) == {
        "shunyuyao.com",
        "sy-yao.com",
        "shunyuyao.github.io",
    }
    assert set(payload["person_identity"]["anchor_work_ids"]) >= {
        "arxiv:2210.03629",
        "arxiv:2305.10601",
        "arxiv:2406.12045",
    }
    assert "ReAct: Synergizing Reasoning and Acting in Language Models" in payload[
        "person_identity"
    ]["anchor_titles"]
    assert "Karthik Narasimhan" in payload["person_identity"]["anchor_coauthors"]
    assert "language agent" in payload["person_identity"]["topic_terms"]
    assert payload["person_identity"]["verified_affiliations"] == [
        {
            "entity_id": "organization_openai",
            "name": "OpenAI",
            "relation": "researcher_at",
            "status": "current",
            "source_url": "https://ysymyth.github.io/",
            "confidence": 0.99,
        },
        {
            "entity_id": "organization_princeton_university",
            "name": "Princeton University",
            "relation": "phd_at",
            "status": "former",
            "source_url": "https://ysymyth.github.io/",
            "confidence": 0.98,
        },
    ]
    assert payload["origin_run_id"] == "expert_corpus_activation_filtered_test"
    assert "https://ysymyth.github.io/" in payload["source_urls"]
    assert "https://github.com/ysymyth" in payload["source_urls"]
    assert {record["id"] for record in payload["source_records"]} >= {
        "src_shunyu_yao_homepage",
        "src_shunyu_yao_github",
        "src_react_paper",
        "src_tree_of_thoughts_paper",
        "src_shunyu_tau_bench_paper",
        "src_shunyu_language_agents_thesis",
        "src_shunyu_swe_agent_paper",
        "src_shunyu_swe_bench_paper",
        "src_shunyu_coala_paper",
        "src_shunyu_intercode_paper",
        "src_shunyu_reflexion_paper",
        "src_shunyu_webshop_paper",
        "src_shunyu_second_half_blog",
    }


def test_expert_corpus_activation_uses_contract_connection_as_state_authority(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _copy_configs(repo)
    capsule_path = init_sqlite(tmp_path / "run.sqlite")

    with sqlite3.connect(capsule_path) as conn:
        conn.row_factory = sqlite3.Row
        result = run_expert_corpus_activation(
            repo_root=repo,
            profile_name="local_dev",
            connection=conn,
            lens_ids=["agent_trajectory_react_lens"],
            timestamp="2026-06-17T02:10:00+00:00",
            run_id="expert_corpus_contract_connection_test",
        )
        row = conn.execute(
            """
            SELECT status, task_json
            FROM exploration_tasks
            WHERE task_type='expert_corpus_backfill'
            """
        ).fetchone()

    assert result["status"] == "pass"
    assert result["stateAuthority"] == "contract_connection"
    assert row is not None
    assert row["status"] == "queued"
    payload = json.loads(row["task_json"])
    assert payload["generated_by"] == "expert_corpus.activate"
    assert payload["origin_run_id"] == "expert_corpus_contract_connection_test"


def test_expert_corpus_audit_reads_contract_state_and_blocks_seed_only_corpus(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _copy_configs(repo)
    capsule_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"

    with sqlite3.connect(capsule_path) as conn:
        conn.row_factory = sqlite3.Row
        run_expert_corpus_activation(
            repo_root=repo,
            profile_name="local_dev",
            connection=conn,
            lens_ids=["agent_trajectory_react_lens"],
            timestamp="2026-06-17T03:10:00+00:00",
            run_id="expert_corpus_audit_test",
        )
        result = run_expert_corpus_audit(
            repo_root=repo,
            connection=conn,
            lens_ids=["agent_trajectory_react_lens"],
            artifact_dir=artifact_dir,
            run_id="expert_corpus_audit_test",
            timestamp="2026-06-17T03:20:00+00:00",
        )

    assert result["status"] == "blocked"
    assert result["stateAuthority"] == "contract_connection"
    assert result["productionReadinessStatus"] == "fail"
    assert result["requestedLensIds"] == ["agent_trajectory_react_lens"]
    assert result["productionNotReadyLensIds"] == ["agent_trajectory_react_lens"]
    assert result["corpusDocumentCount"] >= 2
    assert Path(result["artifactPath"]) == artifact_dir / "expert-corpus-audit.json"
    assert json.loads((artifact_dir / "expert-corpus-audit.json").read_text(encoding="utf-8"))[
        "status"
    ] == "blocked"
