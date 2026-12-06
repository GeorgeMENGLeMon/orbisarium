from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from getinfo.runtime.acceptance_artifact_import import import_acceptance_artifacts


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _valid_vps_artifact() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "status": "pass",
        "createdAt": "2026-06-13T12:00:00Z",
        "profile": "vps_public",
        "checks": [
            {"id": "vps.profile", "status": "pass"},
            {"id": "vps.host_identity", "status": "pass", "system": "Linux", "hasSystemdRuntime": True},
            {
                "id": "vps.public_source_coverage",
                "status": "pass",
                "sourceCount": 18,
                "sourceTypeCount": 9,
                "eventCount": 21,
                "eventSourceCount": 18,
            },
        ],
        "deployment": {"status": "pass", "includeHealth": True},
    }


def _valid_webui_artifact(*, include_source_monitor: bool = True) -> dict[str, object]:
    checks = [
        {"id": "webui_remote.profile", "status": "pass"},
        {"id": "webui_remote.runtime_doctor", "status": "pass"},
        {"id": "webui_remote.ops_feed", "status": "pass"},
        {"id": "webui_remote.latest_report", "status": "pass"},
        {"id": "webui_remote.healthz", "status": "pass"},
    ]
    if include_source_monitor:
        checks.insert(4, {"id": "webui_remote.source_monitor", "status": "pass"})
    return {
        "schemaVersion": 1,
        "status": "pass",
        "createdAt": "2026-06-13T12:00:00Z",
        "profile": "vps_public",
        "webuiUrl": "http://127.0.0.1:8765",
        "endpointSummary": {"passed": len(checks) - 1, "failed": 0, "total": len(checks) - 1},
        "checks": checks,
    }


def test_import_acceptance_artifacts_copies_only_valid_vps_and_webui_evidence(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "vps-export" / "artifacts" / "deployment"
    runtime = tmp_path / "local-runtime"
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _valid_vps_artifact())
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _valid_webui_artifact())
    _write_json(
        source / "source-coverage.json",
        {
            "status": "pass",
            "collector": "source_coverage",
            "dry_run": False,
            "source_count": 18,
            "source_type_count": 9,
            "event_count": 21,
            "event_source_count": 18,
        },
    )
    _write_json(source / "vps-acceptance-20260613T121000Z.json", {**_valid_vps_artifact(), "status": "fail"})

    result = import_acceptance_artifacts(
        source.parent.parent,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
    )

    assert result["status"] == "pass"
    assert result["importedCount"] == 2
    assert result["evidenceImportedCount"] == 1
    imported_names = {Path(item["targetPath"]).name for item in result["imported"]}
    assert imported_names == {
        "vps-acceptance-20260613T120000Z.json",
        "webui-remote-acceptance-20260613T120000Z.json",
    }
    assert (runtime / "artifacts" / "deployment" / "vps-acceptance-20260613T120000Z.json").exists()
    assert (runtime / "artifacts" / "deployment" / "proof-evidence" / "source-coverage.json").exists()
    receipt = Path(result["receiptPath"])
    persisted = json.loads(receipt.read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["skippedCount"] == 1
    assert persisted["skipped"][0]["reason"] == "validation_failed"


def test_import_acceptance_artifacts_rejects_source_with_no_valid_artifacts(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "deployment"
    _write_json(source / "vps-acceptance-20260613T120000Z.json", {**_valid_vps_artifact(), "profile": "local_dev"})

    with pytest.raises(ValueError, match="No valid acceptance artifacts"):
        import_acceptance_artifacts(source, profile_name="local_dev", repo_root=repo, env={"GETINFO_HOME": str(tmp_path / "runtime")})


def test_import_acceptance_artifacts_rejects_webui_without_source_monitor(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "deployment"
    _write_json(
        source / "webui-remote-acceptance-20260613T120000Z.json",
        _valid_webui_artifact(include_source_monitor=False),
    )

    with pytest.raises(ValueError, match="No valid acceptance artifacts"):
        import_acceptance_artifacts(
            source,
            profile_name="local_dev",
            repo_root=repo,
            env={"GETINFO_HOME": str(tmp_path / "runtime")},
        )


def test_import_acceptance_artifacts_rejects_unsafe_tar_member(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    archive = tmp_path / "unsafe.tar.gz"
    payload = b"{}"
    info = tarfile.TarInfo(name="../artifacts/deployment/vps-acceptance-evil.json")
    info.size = len(payload)
    with tarfile.open(archive, "w:gz") as tar:
        tar.addfile(info, io.BytesIO(payload))

    with pytest.raises(ValueError, match="Unsafe acceptance archive member"):
        import_acceptance_artifacts(archive, profile_name="local_dev", repo_root=repo, env={"GETINFO_HOME": str(tmp_path / "runtime")})


def test_import_acceptance_artifacts_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/import_acceptance_artifacts.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Import VPS/WebUI acceptance artifacts" in result.stdout
    assert "--profile" in result.stdout
