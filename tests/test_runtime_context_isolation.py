from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from getinfo.pipeline.contract_runner import run_contract
from getinfo.runtime.context import RuntimeContext, UnsafeRuntimeContext
from getinfo.runtime.env import read_runtime_env_files
from getinfo.utils import read_jsonl


def _minimal_project(root: Path) -> Path:
    (root / "config").mkdir(parents=True)
    (root / "contracts").mkdir()
    (root / "config/models.yaml").write_text('{"providers":{}}', encoding="utf-8")
    (root / "config/sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (root / "config/people-registry.yaml").write_text('{"people":[]}', encoding="utf-8")
    contract = root / "contracts/context-test.yaml"
    contract.write_text(
        json.dumps(
            {
                "id": "context_test",
                "preflight": {
                    "require_writable_artifacts": True,
                    "forbid_enabled_providers": [],
                },
                "steps": [{"id": "noop", "type": "collector.noop", "source_id": "context"}],
            }
        ),
        encoding="utf-8",
    )
    return contract


def test_test_context_rejects_production_database(tmp_path: Path) -> None:
    with pytest.raises(UnsafeRuntimeContext, match="production database"):
        RuntimeContext.from_environment(
            tmp_path,
            env={
                "GETINFO_ENV": "test",
                "GETINFO_RUNTIME_PROFILE": "test",
                "GETINFO_HOME": str(tmp_path / "runtime"),
                "GETINFO_DATABASE_URL": "postgresql://prod.example/getinfo",
            },
        )


def test_test_context_rejects_local_database_without_test_identity(tmp_path: Path) -> None:
    with pytest.raises(UnsafeRuntimeContext, match="production database"):
        RuntimeContext.from_environment(
            tmp_path,
            env={
                "GETINFO_ENV": "test",
                "GETINFO_RUNTIME_PROFILE": "test",
                "GETINFO_HOME": str(tmp_path / "runtime"),
                "GETINFO_DATABASE_URL": "postgresql://localhost/getinformation",
            },
        )


def test_capsule_context_rejects_inherited_database_url(tmp_path: Path) -> None:
    with pytest.raises(UnsafeRuntimeContext, match="capsule context cannot use"):
        RuntimeContext.from_environment(
            tmp_path / "repo",
            env={
                "GETINFO_ENV": "capsule",
                "GETINFO_RUNTIME_PROFILE": "capsule",
                "GETINFO_HOME": str(tmp_path / "capsule-runtime"),
                "GETINFO_CAPSULE_PATH": str(tmp_path / "capsule.sqlite"),
                "GETINFO_DATABASE_URL": "postgresql://prod.example/getinformation",
            },
        )


def test_test_context_uses_only_isolated_roots(tmp_path: Path) -> None:
    context = RuntimeContext.for_test(tmp_path)

    assert context.environment == "test"
    assert context.data_root.is_relative_to(tmp_path)
    assert context.artifact_root.is_relative_to(tmp_path)
    assert context.report_root.is_relative_to(tmp_path)
    assert context.database_url is None
    assert context.runtime_state_db.is_relative_to(tmp_path)
    assert context.capsule_path is not None and context.capsule_path.is_relative_to(tmp_path)


def test_contract_uses_injected_runtime_context(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    contract = _minimal_project(project)
    context = RuntimeContext.for_test(tmp_path / "isolated", repo_root=project)

    def fail_if_production_mirror(*args, **kwargs):
        raise AssertionError("isolated contract attempted a production PostgreSQL mirror")

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.mirror_sqlite_to_postgres",
        fail_if_production_mirror,
    )
    result = run_contract(
        contract,
        project_root=project,
        runtime_context=context,
        dry_run=True,
        run_id="context_isolated",
    )

    artifact_dir = Path(result["artifact_dir"])
    assert result["status"] == "passed"
    assert artifact_dir.is_relative_to(context.artifact_root)
    assert context.runtime_state_db.exists()
    assert not (project / "data/runtime.sqlite").exists()
    context_event = next(
        event
        for event in read_jsonl(artifact_dir / "trace.jsonl")
        if event["event"] == "runtime.context"
    )
    assert context_event["environment"] == "test"
    assert context_event["databaseConfigured"] is False


def test_env_file_can_be_read_without_mutating_process_environment(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / "private.env"
    env_file.write_text("CPA_API_KEY=private-test-key\n", encoding="utf-8")
    os.environ.pop("CPA_API_KEY", None)

    result = read_runtime_env_files(
        repo_root=tmp_path,
        base_env={"GETINFO_ENV_FILE": str(env_file)},
    )

    assert result["environment"]["CPA_API_KEY"] == "private-test-key"
    assert "CPA_API_KEY" not in os.environ


def test_ai_mode_resolution_never_loads_env_files_implicitly() -> None:
    from getinfo.intelligence import ai_agents

    assert not hasattr(ai_agents, "load_runtime_env_files")
    assert ai_agents._mode_enabled("off") == "off"
