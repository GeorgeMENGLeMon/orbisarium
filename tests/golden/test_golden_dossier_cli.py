from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _script_module(script_name: str):
    path = ROOT / "scripts" / script_name
    spec = importlib.util.spec_from_file_location(script_name.replace(".py", ""), path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixture_run_writes_explicit_fixture_artifacts_deterministically(tmp_path: Path) -> None:
    module = _script_module("run_golden_dossier.py")

    receipt = module.run_golden_dossier(
        case_id="kernel_design_autoresearch",
        mode="fixture",
        output_root=tmp_path,
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        fixture_path=ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json",
        run_id="fixture-test-run",
    )

    run_dir = tmp_path / "kernel_design_autoresearch" / "fixture-test-run"
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    evaluation = json.loads((run_dir / "evaluation.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "fixture_pass"
    assert receipt["live_acceptance"] is False
    assert receipt["artifact_mode"] == "fixture"
    assert manifest["mode"] == "fixture"
    assert manifest["manifest_origin"] == "fixture"
    assert evaluation["status"] == "fixture_pass"
    assert evaluation["live_acceptance"] is False


def test_live_run_without_state_db_writes_a_precise_blocked_receipt(tmp_path: Path) -> None:
    module = _script_module("run_golden_dossier.py")

    receipt = module.run_golden_dossier(
        case_id="kernel_design_autoresearch",
        mode="live",
        output_root=tmp_path,
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        run_id="live-missing-db",
    )

    run_dir = tmp_path / "kernel_design_autoresearch" / "live-missing-db"
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    evaluation = json.loads((run_dir / "evaluation.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "blocked"
    assert receipt["blocking_stage"] == "manifest_build"
    assert receipt["build_blockers"] == ["state_db_required"]
    assert receipt["evaluation_blockers"] == evaluation["blockers"]
    assert "manifest_build:state_db_required" in receipt["blockers"]
    assert manifest["mode"] == "live"
    assert manifest["build_receipt"] == {"status": "blocked", "blockers": ["state_db_required"]}
    assert "manifest_build:state_db_required" in evaluation["blockers"]


def test_live_run_finalizes_the_explicit_persisted_run_before_evaluation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    module = _script_module("run_golden_dossier.py")
    state_db = tmp_path / "runtime.sqlite"
    sqlite3.connect(state_db).close()
    calls: dict[str, object] = {}

    def fake_finalizer(
        conn,
        *,
        run_id: str,
        case_id: str,
        dossier_id: str,
        artifact_dir: Path,
        config_path: Path,
        formal_revision_executor=None,
    ) -> dict[str, object]:
        calls.update(
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            artifact_dir=artifact_dir,
            config_path=config_path,
        )
        return {
            "status": "pass",
            "manifest": {
                "schemaVersion": 1,
                "case_id": case_id,
                "dossier_id": dossier_id,
                "mode": "live",
                "manifest_origin": "persisted_runtime",
                "build_receipt": {"status": "pass", "blockers": []},
            },
            "evaluation": {
                "case_id": case_id,
                "dossier_id": dossier_id,
                "status": "pass",
                "blockers": [],
                "live_acceptance": True,
            },
            "producer_diagnostics": {"paper_atlas": {"receipts_written": 1}},
        }

    monkeypatch.setattr(module, "finalize_golden_dossier_run", fake_finalizer)
    receipt = module.run_golden_dossier(
        case_id="kernel_design_autoresearch",
        mode="live",
        output_root=tmp_path / "out",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        state_db=state_db,
        dossier_id="dossier_live",
        run_id="persisted-research-run",
    )

    assert receipt["status"] == "pass"
    assert receipt["live_acceptance"] is True
    assert receipt["run_id"] == "persisted-research-run"
    assert calls == {
        "run_id": "persisted-research-run",
        "case_id": "kernel_design_autoresearch",
        "dossier_id": "dossier_live",
        "artifact_dir": tmp_path
        / "out"
        / "kernel_design_autoresearch"
        / "persisted-research-run"
        / "runtime",
        "config_path": ROOT / "config" / "golden-dossiers.yaml",
    }


def test_live_run_requires_an_explicit_persisted_run_id(tmp_path: Path) -> None:
    module = _script_module("run_golden_dossier.py")
    state_db = tmp_path / "runtime.sqlite"
    sqlite3.connect(state_db).close()

    receipt = module.run_golden_dossier(
        case_id="kernel_design_autoresearch",
        mode="live",
        output_root=tmp_path / "out",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        state_db=state_db,
        dossier_id="dossier_live",
    )

    assert receipt["status"] == "blocked"
    assert receipt["build_blockers"] == ["run_id_required_for_live"]


def test_evaluate_cli_writes_a_deterministic_fixture_receipt(tmp_path: Path) -> None:
    module = _script_module("evaluate_golden_dossier.py")
    output = tmp_path / "evaluation.json"

    receipt = module.evaluate_manifest(
        case_id="kernel_design_autoresearch",
        manifest_path=ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        output_path=output,
    )

    persisted = json.loads(output.read_text(encoding="utf-8"))
    assert receipt == persisted
    assert receipt["status"] == "fixture_pass"
    assert receipt["live_acceptance"] is False
    assert receipt["artifact_mode"] == "fixture"


def test_evaluate_cli_writes_an_invalid_receipt_for_an_unreadable_config(tmp_path: Path) -> None:
    module = _script_module("evaluate_golden_dossier.py")
    output = tmp_path / "evaluation.json"

    receipt = module.evaluate_manifest(
        case_id="kernel_design_autoresearch",
        manifest_path=ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json",
        config_path=tmp_path / "missing-config.json",
        output_path=output,
    )

    assert receipt == json.loads(output.read_text(encoding="utf-8"))
    assert receipt["status"] == "invalid"
    assert receipt["blockers"] == ["golden_config_invalid_or_unreadable"]


def test_fixture_loader_rejects_private_source_bodies_and_secrets(tmp_path: Path) -> None:
    module = _script_module("run_golden_dossier.py")
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json").read_text(
            encoding="utf-8"
        )
    )
    fixture["evidence"][0]["raw_text"] = "private captured source body"
    fixture_path = tmp_path / "unsafe-fixture.json"
    fixture_path.write_text(json.dumps(fixture), encoding="utf-8")

    receipt = module.run_golden_dossier(
        case_id="kernel_design_autoresearch",
        mode="fixture",
        output_root=tmp_path / "out",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
        fixture_path=fixture_path,
        run_id="unsafe-fixture",
    )

    assert receipt["status"] == "blocked"
    assert receipt["blocking_stage"] == "manifest_build"
    assert "fixture_private_or_secret_content_forbidden" in receipt["build_blockers"]
    assert "manifest_build:fixture_private_or_secret_content_forbidden" in receipt["blockers"]


def test_default_run_ids_do_not_overwrite_same_second_history(tmp_path: Path) -> None:
    module = _script_module("run_golden_dossier.py")
    kwargs = {
        "case_id": "kernel_design_autoresearch",
        "mode": "fixture",
        "output_root": tmp_path,
        "config_path": ROOT / "config" / "golden-dossiers.yaml",
        "fixture_path": ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json",
    }

    module.run_golden_dossier(**kwargs)
    module.run_golden_dossier(**kwargs)

    run_dirs = list((tmp_path / "kernel_design_autoresearch").iterdir())
    assert len(run_dirs) == 2
    assert all((path / "evaluation.json").is_file() for path in run_dirs)


def test_direct_cli_process_cannot_promote_a_forged_live_fixture(tmp_path: Path) -> None:
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json").read_text(
            encoding="utf-8"
        )
    )
    fixture["mode"] = "live"
    fixture["manifest_origin"] = "persisted_runtime"
    manifest_path = tmp_path / "forged-live.json"
    output_path = tmp_path / "evaluation.json"
    manifest_path.write_text(json.dumps(fixture), encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "evaluate_golden_dossier.py"),
            "--case",
            "kernel_design_autoresearch",
            "--manifest",
            str(manifest_path),
            "--config",
            str(ROOT / "config" / "golden-dossiers.yaml"),
            "--output",
            str(output_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    receipt = json.loads(output_path.read_text(encoding="utf-8"))
    assert completed.returncode == 1
    assert receipt["status"] == "blocked"
    assert receipt["live_acceptance"] is False
    assert receipt["live_readiness_blockers"] == ["persisted_runtime_evaluator_required"]
