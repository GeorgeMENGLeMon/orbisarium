from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.deployment_proof import verify_deployment_proof


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _vps_artifact(*, include_public_source_coverage: bool = True) -> dict[str, object]:
    checks = [
        {"id": "vps.profile", "status": "pass"},
        {"id": "vps.host_identity", "status": "pass", "system": "Linux"},
    ]
    if include_public_source_coverage:
        checks.append(
            {
                "id": "vps.public_source_coverage",
                "status": "pass",
                "sourceCount": 18,
                "sourceTypeCount": 9,
                "eventCount": 21,
                "eventSourceCount": 18,
            }
        )
    return {
        "schemaVersion": 1,
        "status": "pass",
        "profile": "vps_public",
        "deployment": {"status": "pass"},
        "checks": checks,
    }


def _webui_artifact(*, include_source_monitor: bool = True) -> dict[str, object]:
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
        "profile": "vps_public",
        "endpointSummary": {"passed": len(checks) - 1, "failed": 0, "total": len(checks) - 1},
        "checks": checks,
    }


def _remote_artifact() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "status": "pass",
        "preflight": {"status": "pass"},
        "remote": {"status": "pass"},
        "import": {"status": "pass", "importedCount": 2, "evidenceImportedCount": 1},
        "fetch": {
            "remoteArtifactSources": [
                "/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T120000Z.json",
                "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T120000Z.json",
            ]
        },
    }


def _source_coverage_artifact() -> dict[str, object]:
    return {
        "status": "pass",
        "collector": "source_coverage",
        "dry_run": False,
        "source_count": 18,
        "source_type_count": 9,
        "event_count": 21,
        "event_source_count": 18,
    }


def test_verify_deployment_proof_writes_pass_receipt_for_linked_remote_vps_and_webui_artifacts(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    _write_json(source / "remote-vps-acceptance-20260613T120000Z.json", _remote_artifact())
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact())
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _webui_artifact())
    _write_json(source / "source-coverage.json", _source_coverage_artifact())

    result = verify_deployment_proof(
        source.parent.parent,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:30:00Z",
    )

    assert result["status"] == "pass"
    assert result["completeProof"] is True
    assert result["contracts"]["remoteRunner"]["status"] == "pass"
    assert result["contracts"]["vpsAcceptance"]["status"] == "pass"
    assert result["contracts"]["webuiRemoteAcceptance"]["status"] == "pass"
    assert result["contracts"]["sourceCoverageEvidence"]["status"] == "pass"
    assert result["contracts"]["sourceLinkage"]["status"] == "pass"
    receipt = Path(result["receiptPath"])
    assert receipt.name == "deployment-proof-verification-20260613T123000Z.json"
    assert json.loads(receipt.read_text(encoding="utf-8"))["status"] == "pass"


def test_verify_deployment_proof_rejects_split_or_unlinked_artifacts(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    _write_json(
        source / "remote-vps-acceptance-20260613T120000Z.json",
        {
            **_remote_artifact(),
            "fetch": {
                "remoteArtifactSources": [
                    "/opt/getinformation/artifacts/deployment/vps-acceptance-other.json",
                    "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-other.json",
                ]
            },
        },
    )
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact())
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _webui_artifact())

    result = verify_deployment_proof(
        source,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:31:00Z",
    )

    assert result["status"] == "fail"
    assert result["completeProof"] is False
    assert result["contracts"]["sourceLinkage"]["status"] == "fail"
    assert "vps_artifact_not_referenced_by_remote_runner" in result["contracts"]["sourceLinkage"]["reasons"]
    assert Path(result["receiptPath"]).exists()


def test_verify_deployment_proof_rejects_vps_artifact_without_public_source_coverage(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    _write_json(source / "remote-vps-acceptance-20260613T120000Z.json", _remote_artifact())
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact(include_public_source_coverage=False))
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _webui_artifact())
    _write_json(source / "source-coverage.json", _source_coverage_artifact())

    result = verify_deployment_proof(
        source,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:32:00Z",
    )

    assert result["status"] == "fail"
    assert result["completeProof"] is False
    assert result["contracts"]["vpsAcceptance"]["status"] == "fail"
    assert "vps.public_source_coverage_not_pass" in result["contracts"]["vpsAcceptance"]["reasons"]


def test_verify_deployment_proof_rejects_remote_runner_without_imported_coverage_evidence(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    remote = _remote_artifact()
    remote["import"] = {"status": "pass", "importedCount": 2, "evidenceImportedCount": 0}
    _write_json(source / "remote-vps-acceptance-20260613T120000Z.json", remote)
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact())
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _webui_artifact())
    _write_json(source / "source-coverage.json", _source_coverage_artifact())

    result = verify_deployment_proof(
        source,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:33:00Z",
    )

    assert result["status"] == "fail"
    assert result["completeProof"] is False
    assert result["contracts"]["remoteRunner"]["status"] == "fail"
    assert "evidence_imported_count_below_1" in result["contracts"]["remoteRunner"]["reasons"]


def test_verify_deployment_proof_rejects_webui_artifact_without_source_monitor(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    _write_json(source / "remote-vps-acceptance-20260613T120000Z.json", _remote_artifact())
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact())
    _write_json(
        source / "webui-remote-acceptance-20260613T120000Z.json",
        _webui_artifact(include_source_monitor=False),
    )
    _write_json(source / "source-coverage.json", _source_coverage_artifact())

    result = verify_deployment_proof(
        source,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:34:00Z",
    )

    assert result["status"] == "fail"
    assert result["completeProof"] is False
    assert result["contracts"]["webuiRemoteAcceptance"]["status"] == "fail"
    assert "webui_remote.source_monitor_not_pass" in result["contracts"]["webuiRemoteAcceptance"]["reasons"]


def test_verify_deployment_proof_rejects_missing_source_coverage_evidence_file(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    source = tmp_path / "proof-return" / "artifacts" / "deployment"
    runtime = tmp_path / "runtime"
    _write_json(source / "remote-vps-acceptance-20260613T120000Z.json", _remote_artifact())
    _write_json(source / "vps-acceptance-20260613T120000Z.json", _vps_artifact())
    _write_json(source / "webui-remote-acceptance-20260613T120000Z.json", _webui_artifact())

    result = verify_deployment_proof(
        source,
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        timestamp="2026-06-13T12:35:00Z",
    )

    assert result["status"] == "fail"
    assert result["completeProof"] is False
    assert result["contracts"]["sourceCoverageEvidence"]["status"] == "missing"
    assert "missing_artifact" in result["contracts"]["sourceCoverageEvidence"]["reasons"]


def test_verify_deployment_proof_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/verify_deployment_proof.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Verify returned VPS deployment proof artifacts" in result.stdout
    assert "--profile" in result.stdout
