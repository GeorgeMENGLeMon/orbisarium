from __future__ import annotations

from pathlib import Path

from getinfo.runtime.remote_acceptance_suite import run_remote_acceptance_suite


def test_remote_acceptance_suite_passes_only_when_deployment_proof_is_complete(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")

    def fake_deploy(**kwargs):
        return {
            "status": "pass",
            "mode": "deploy",
            "validation": {"status": "pass", "blockers": []},
            "bootstrap": {"status": "pass"},
            "acceptance": {"status": "pass"},
            "proofVerification": {"status": "pass", "completeProof": True},
            "receiptPath": str(runtime / "artifacts" / "deployment" / "remote-vps-deploy.json"),
        }

    monkeypatch.setattr("getinfo.runtime.remote_acceptance_suite.run_remote_vps_deploy", fake_deploy)
    result = run_remote_acceptance_suite(
        host="azureuser@example.test",
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        timestamp="2026-06-14T10:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["missingProof"] == []
    assert Path(result["receiptPath"]).exists()


def test_remote_acceptance_suite_does_not_count_validate_only_as_remote_proof(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")

    def fake_deploy(**kwargs):
        return {
            "status": "validation_pass",
            "mode": "validate_only",
            "validation": {"status": "pass", "blockers": []},
            "bootstrap": None,
            "acceptance": None,
            "proofVerification": None,
            "receiptPath": str(runtime / "artifacts" / "deployment" / "remote-vps-deploy.json"),
        }

    monkeypatch.setattr("getinfo.runtime.remote_acceptance_suite.run_remote_vps_deploy", fake_deploy)
    result = run_remote_acceptance_suite(
        host="azureuser@example.test",
        bundle_path=bundle,
        repo_url="https://example.test/getinformation-codex.git",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        validate_only=True,
        timestamp="2026-06-14T10:01:00Z",
    )

    assert result["status"] == "waiting_for_remote_proof"
    assert result["missingProof"] == ["remote_execution_not_run"]
    assert Path(result["receiptPath"]).exists()


def test_remote_acceptance_suite_surfaces_input_validation_blockers(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(b"bundle")

    def fake_deploy(**kwargs):
        return {
            "status": "fail",
            "mode": "deploy",
            "validation": {"status": "fail", "blockers": ["placeholder_host", "placeholder_repo_url"]},
            "bootstrap": None,
            "acceptance": None,
            "proofVerification": None,
            "receiptPath": str(runtime / "artifacts" / "deployment" / "remote-vps-deploy.json"),
        }

    monkeypatch.setattr("getinfo.runtime.remote_acceptance_suite.run_remote_vps_deploy", fake_deploy)
    result = run_remote_acceptance_suite(
        host="azureuser@<vm-public-ip>",
        bundle_path=bundle,
        repo_url="<YOUR_REPO_URL>",
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        timestamp="2026-06-14T10:02:00Z",
    )

    assert result["status"] == "fail"
    assert result["missingProof"] == ["placeholder_host", "placeholder_repo_url"]
    assert Path(result["receiptPath"]).exists()


def test_remote_acceptance_suite_can_verify_existing_remote_runtime(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    evidence_dir = deployment_dir / "proof-evidence"
    evidence_dir.mkdir(parents=True)
    (deployment_dir / "vps-acceptance-20260617T060000Z.json").write_text(
        """{
          "schemaVersion": 1,
          "status": "pass",
          "profile": "vps_public",
          "deployment": {"status": "pass"},
          "checks": [
            {"id": "vps.profile", "status": "pass"},
            {"id": "vps.host_identity", "status": "pass", "system": "Linux", "hasSystemdRuntime": true},
            {"id": "vps.public_source_coverage", "status": "pass", "sourceCount": 18, "sourceTypeCount": 9, "eventCount": 21, "eventSourceCount": 18}
          ]
        }""",
        encoding="utf-8",
    )
    (deployment_dir / "webui-remote-acceptance-20260617T060000Z.json").write_text(
        """{
          "schemaVersion": 1,
          "status": "pass",
          "profile": "vps_public",
          "endpointSummary": {"passed": 5, "failed": 0, "total": 5},
          "checks": [
            {"id": "webui_remote.profile", "status": "pass"},
            {"id": "webui_remote.runtime_doctor", "status": "pass"},
            {"id": "webui_remote.ops_feed", "status": "pass"},
            {"id": "webui_remote.latest_report", "status": "pass"},
            {"id": "webui_remote.source_monitor", "status": "pass"},
            {"id": "webui_remote.healthz", "status": "pass"}
          ]
        }""",
        encoding="utf-8",
    )
    (evidence_dir / "source-coverage.json").write_text(
        """{
          "status": "pass",
          "collector": "source_coverage",
          "dry_run": false,
          "source_count": 18,
          "source_type_count": 9,
          "event_count": 21,
          "event_source_count": 18
        }""",
        encoding="utf-8",
    )

    def fake_remote_acceptance(**kwargs):
        remote_runner_path = deployment_dir / "remote-vps-acceptance-20260617T060000Z.json"
        payload = {
            "schemaVersion": 1,
            "status": "pass",
            "preflight": {"status": "pass"},
            "remote": {"status": "pass"},
            "fetch": {
                "remoteArtifactSources": [
                    "/opt/getinformation/artifacts/deployment/vps-acceptance-20260617T060000Z.json",
                    "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260617T060000Z.json",
                    "/opt/getinformation/artifacts/runs/2026-06-17/remote_public_source_coverage_acceptance/source-coverage.json",
                ]
            },
            "import": {"importedCount": 2, "evidenceImportedCount": 1},
            "receiptPath": str(remote_runner_path),
        }
        remote_runner_path.write_text(__import__("json").dumps(payload), encoding="utf-8")
        return payload

    monkeypatch.setattr(
        "getinfo.runtime.remote_acceptance_suite.run_remote_vps_acceptance",
        fake_remote_acceptance,
    )

    result = run_remote_acceptance_suite(
        host="info",
        existing_remote=True,
        local_profile="local_dev",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        repo_root=repo,
        include_cost_guard=False,
        require_ai_secrets=False,
        require_search_secrets=False,
        timestamp="2026-06-17T06:00:00Z",
    )

    assert result["status"] == "pass"
    assert result["existingRemote"] is True
    assert result["deployment"]["mode"] == "existing_remote"
    assert result["deployment"]["proofVerification"]["status"] == "pass"
    assert result["deployment"]["proofVerification"]["completeProof"] is True
    assert result["missingProof"] == []
    assert Path(result["receiptPath"]).exists()
