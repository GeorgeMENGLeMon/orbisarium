from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.acceptance_artifact_import import (
    _artifact_stamp,
    _load_json,
    _prepare_source,
    _validate_source_coverage_evidence,
    _validate_vps_artifact,
    _validate_webui_artifact,
)
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _candidate_paths(root: Path, pattern: str) -> list[Path]:
    return sorted(path for path in root.rglob(pattern) if path.is_file())


def _remote_runner_contract(path: Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    if payload.get("status") != "pass":
        reasons.append("status_not_pass")
    preflight = payload.get("preflight") if isinstance(payload.get("preflight"), Mapping) else {}
    if preflight.get("status") != "pass":
        reasons.append("preflight_not_pass")
    remote = payload.get("remote") if isinstance(payload.get("remote"), Mapping) else {}
    if remote.get("status") != "pass":
        reasons.append("remote_not_pass")
    imported = payload.get("import") if isinstance(payload.get("import"), Mapping) else {}
    try:
        imported_count = int(imported.get("importedCount") or 0)
    except Exception:
        imported_count = 0
    if imported_count < 2:
        reasons.append("imported_count_below_2")
    try:
        evidence_imported_count = int(imported.get("evidenceImportedCount") or 0)
    except Exception:
        evidence_imported_count = 0
    if evidence_imported_count < 1:
        reasons.append("evidence_imported_count_below_1")
    fetch = payload.get("fetch") if isinstance(payload.get("fetch"), Mapping) else {}
    sources = fetch.get("remoteArtifactSources")
    if not isinstance(sources, list) or len(sources) < 2:
        reasons.append("remote_artifact_sources_missing")
        sources = []
    return {
        "status": "pass" if not reasons else "fail",
        "artifactPath": str(path),
        "artifactName": path.name,
        "reasons": reasons,
        "importedCount": imported_count,
        "evidenceImportedCount": evidence_imported_count,
        "remoteArtifactSources": [str(item) for item in sources],
    }


def _first_valid_contract(
    root: Path,
    *,
    pattern: str,
    validator,
    contract_id: str,
) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    for path in _candidate_paths(root, pattern):
        try:
            payload = _load_json(path)
            valid, reasons = validator(payload)
        except Exception as exc:
            valid = False
            reasons = [f"invalid_json:{exc.__class__.__name__}"]
        contract = {
            "status": "pass" if valid else "fail",
            "artifactPath": str(path),
            "artifactName": path.name,
            "reasons": reasons,
        }
        candidates.append(contract)
        if valid:
            return {**contract, "candidateCount": len(_candidate_paths(root, pattern))}
    return {
        "status": "missing" if not candidates else "fail",
        "artifactPath": "",
        "artifactName": "",
        "reasons": ["missing_artifact"] if not candidates else candidates[0]["reasons"],
        "candidateCount": len(candidates),
        "failedCandidates": candidates[:5],
        "contractId": contract_id,
    }


def _first_valid_remote_runner(root: Path) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    for path in _candidate_paths(root, "remote-vps-acceptance-*.json"):
        try:
            payload = _load_json(path)
            contract = _remote_runner_contract(path, payload)
        except Exception as exc:
            contract = {
                "status": "fail",
                "artifactPath": str(path),
                "artifactName": path.name,
                "reasons": [f"invalid_json:{exc.__class__.__name__}"],
                "remoteArtifactSources": [],
            }
        candidates.append(contract)
        if contract["status"] == "pass":
            return {**contract, "candidateCount": len(_candidate_paths(root, "remote-vps-acceptance-*.json"))}
    return {
        "status": "missing" if not candidates else "fail",
        "artifactPath": "",
        "artifactName": "",
        "reasons": ["missing_artifact"] if not candidates else candidates[0]["reasons"],
        "remoteArtifactSources": [],
        "candidateCount": len(candidates),
        "failedCandidates": candidates[:5],
    }


def _source_linkage_contract(
    *,
    remote_runner: Mapping[str, Any],
    vps_acceptance: Mapping[str, Any],
    webui_acceptance: Mapping[str, Any],
) -> dict[str, Any]:
    reasons: list[str] = []
    source_names = {Path(str(item)).name for item in remote_runner.get("remoteArtifactSources", [])}
    vps_name = str(vps_acceptance.get("artifactName") or "")
    webui_name = str(webui_acceptance.get("artifactName") or "")
    if not source_names:
        reasons.append("remote_sources_missing")
    if not vps_name or vps_name not in source_names:
        reasons.append("vps_artifact_not_referenced_by_remote_runner")
    if not webui_name or webui_name not in source_names:
        reasons.append("webui_artifact_not_referenced_by_remote_runner")
    return {
        "status": "pass" if not reasons else "fail",
        "reasons": reasons,
        "remoteSourceNames": sorted(source_names),
        "vpsArtifactName": vps_name,
        "webuiArtifactName": webui_name,
    }


def verify_deployment_proof(
    source: str | Path,
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    source_path = Path(source).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    created_at = timestamp or utc_now()
    stage, tmp = _prepare_source(source_path)
    try:
        remote_runner = _first_valid_remote_runner(stage)
        vps_acceptance = _first_valid_contract(
            stage,
            pattern="vps-acceptance-*.json",
            validator=_validate_vps_artifact,
            contract_id="vps_acceptance",
        )
        webui_acceptance = _first_valid_contract(
            stage,
            pattern="webui-remote-acceptance-*.json",
            validator=_validate_webui_artifact,
            contract_id="webui_remote_acceptance",
        )
        source_coverage_evidence = _first_valid_contract(
            stage,
            pattern="source-coverage.json",
            validator=_validate_source_coverage_evidence,
            contract_id="source_coverage_evidence",
        )
        source_linkage = _source_linkage_contract(
            remote_runner=remote_runner,
            vps_acceptance=vps_acceptance,
            webui_acceptance=webui_acceptance,
        )
    finally:
        if tmp is not None:
            tmp.cleanup()

    contracts = {
        "remoteRunner": remote_runner,
        "vpsAcceptance": vps_acceptance,
        "webuiRemoteAcceptance": webui_acceptance,
        "sourceCoverageEvidence": source_coverage_evidence,
        "sourceLinkage": source_linkage,
    }
    complete = all(contract.get("status") == "pass" for contract in contracts.values())
    receipt_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"deployment-proof-verification-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": "pass" if complete else "fail",
        "createdAt": created_at,
        "profile": profile.name,
        "source": str(source_path),
        "completeProof": complete,
        "contracts": contracts,
        "receiptPath": str(receipt_path),
    }
    write_json(receipt_path, result)
    return result
