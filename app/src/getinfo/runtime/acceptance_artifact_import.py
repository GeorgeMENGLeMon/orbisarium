from __future__ import annotations

import json
import re
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json

ACCEPTANCE_PATTERNS = (
    "vps-acceptance-*.json",
    "webui-remote-acceptance-*.json",
)

EVIDENCE_PATTERNS = (
    "source-coverage.json",
)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _safe_rel(path: str) -> bool:
    candidate = Path(path)
    return not candidate.is_absolute() and ".." not in candidate.parts


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("artifact JSON must be an object")
    return payload


def _checks_by_id(payload: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    checks = payload.get("checks")
    if not isinstance(checks, list):
        return {}
    result: dict[str, Mapping[str, Any]] = {}
    for check in checks:
        if isinstance(check, Mapping):
            result[str(check.get("id") or "")] = check
    return result


def _validate_vps_artifact(payload: Mapping[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if payload.get("status") != "pass":
        reasons.append("status_not_pass")
    if payload.get("profile") != "vps_public":
        reasons.append("profile_not_vps_public")
    deployment = payload.get("deployment") if isinstance(payload.get("deployment"), Mapping) else {}
    if deployment.get("status") != "pass":
        reasons.append("deployment_not_pass")
    checks = _checks_by_id(payload)
    for check_id in ("vps.profile", "vps.host_identity", "vps.public_source_coverage"):
        if checks.get(check_id, {}).get("status") != "pass":
            reasons.append(f"{check_id}_not_pass")
    host = checks.get("vps.host_identity", {})
    if host and host.get("system") not in {"Linux", None}:
        reasons.append("host_not_linux")
    return not reasons, reasons


def _validate_webui_artifact(payload: Mapping[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if payload.get("status") != "pass":
        reasons.append("status_not_pass")
    if payload.get("profile") != "vps_public":
        reasons.append("profile_not_vps_public")
    endpoint_summary = payload.get("endpointSummary") if isinstance(payload.get("endpointSummary"), Mapping) else {}
    passed = int(endpoint_summary.get("passed") or 0)
    total = int(endpoint_summary.get("total") or 0)
    failed = int(endpoint_summary.get("failed") or 0)
    if total < 5 or passed < total or failed != 0:
        reasons.append("endpoints_not_all_passed")
    checks = _checks_by_id(payload)
    for check_id in (
        "webui_remote.profile",
        "webui_remote.runtime_doctor",
        "webui_remote.ops_feed",
        "webui_remote.latest_report",
        "webui_remote.source_monitor",
        "webui_remote.healthz",
    ):
        if checks.get(check_id, {}).get("status") != "pass":
            reasons.append(f"{check_id}_not_pass")
    return not reasons, reasons


def _validate_source_coverage_evidence(payload: Mapping[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if payload.get("status") != "pass":
        reasons.append("status_not_pass")
    if payload.get("collector") != "source_coverage":
        reasons.append("collector_not_source_coverage")
    if payload.get("dry_run") is not False:
        reasons.append("dry_run_not_false")
    for field in ("source_count", "source_type_count", "event_count", "event_source_count"):
        try:
            value = int(payload.get(field) or 0)
        except Exception:
            value = 0
        if value < 1:
            reasons.append(f"{field}_below_1")
    return not reasons, reasons


def _validate_acceptance_artifact(path: Path, payload: Mapping[str, Any]) -> tuple[bool, list[str], str]:
    name = path.name
    if name.startswith("vps-acceptance-"):
        valid, reasons = _validate_vps_artifact(payload)
        return valid, reasons, "vps_acceptance"
    if name.startswith("webui-remote-acceptance-"):
        valid, reasons = _validate_webui_artifact(payload)
        return valid, reasons, "webui_remote_acceptance"
    return False, ["unsupported_acceptance_artifact"], "unknown"


def _validate_evidence_artifact(path: Path, payload: Mapping[str, Any]) -> tuple[bool, list[str], str]:
    if path.name == "source-coverage.json":
        valid, reasons = _validate_source_coverage_evidence(payload)
        return valid, reasons, "source_coverage_evidence"
    return False, ["unsupported_evidence_artifact"], "unknown"


def _candidate_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for pattern in ACCEPTANCE_PATTERNS:
        paths.extend(path for path in root.rglob(pattern) if path.is_file())
    return sorted(set(paths))


def _evidence_candidate_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for pattern in EVIDENCE_PATTERNS:
        paths.extend(path for path in root.rglob(pattern) if path.is_file())
    return sorted(set(paths))


def _prepare_source(source: Path) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    if source.is_dir():
        return source, None
    if not source.is_file():
        raise FileNotFoundError(source)
    tmp = tempfile.TemporaryDirectory(prefix="getinfo-acceptance-import-")
    stage = Path(tmp.name) / "stage"
    stage.mkdir()
    with tarfile.open(source, "r:gz") as archive:
        for member in archive.getmembers():
            if not _safe_rel(member.name):
                tmp.cleanup()
                raise ValueError(f"Unsafe acceptance archive member path: {member.name}")
        archive.extractall(stage, filter="data")
    return stage, tmp


def import_acceptance_artifacts(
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
    imported: list[dict[str, Any]] = []
    imported_evidence: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    target_dir = profile.paths["home"] / "artifacts" / "deployment"
    try:
        for candidate in _candidate_paths(stage):
            try:
                payload = _load_json(candidate)
            except Exception as exc:
                skipped.append(
                    {
                        "sourcePath": str(candidate),
                        "reason": "invalid_json",
                        "errorType": exc.__class__.__name__,
                    }
                )
                continue
            valid, reasons, artifact_type = _validate_acceptance_artifact(candidate, payload)
            if not valid:
                skipped.append(
                    {
                        "sourcePath": str(candidate),
                        "artifactType": artifact_type,
                        "reason": "validation_failed",
                        "validationReasons": reasons,
                    }
                )
                continue
            target = target_dir / candidate.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, target)
            imported.append(
                {
                    "sourcePath": str(candidate),
                    "targetPath": str(target),
                    "artifactType": artifact_type,
                    "profile": payload.get("profile"),
                    "status": payload.get("status"),
                }
            )
        evidence_dir = target_dir / "proof-evidence"
        for candidate in _evidence_candidate_paths(stage):
            try:
                payload = _load_json(candidate)
            except Exception as exc:
                skipped.append(
                    {
                        "sourcePath": str(candidate),
                        "reason": "invalid_json",
                        "errorType": exc.__class__.__name__,
                    }
                )
                continue
            valid, reasons, artifact_type = _validate_evidence_artifact(candidate, payload)
            if not valid:
                skipped.append(
                    {
                        "sourcePath": str(candidate),
                        "artifactType": artifact_type,
                        "reason": "validation_failed",
                        "validationReasons": reasons,
                    }
                )
                continue
            target = evidence_dir / candidate.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, target)
            imported_evidence.append(
                {
                    "sourcePath": str(candidate),
                    "targetPath": str(target),
                    "artifactType": artifact_type,
                    "status": payload.get("status"),
                    "eventCount": payload.get("event_count"),
                    "sourceCount": payload.get("source_count"),
                }
            )
    finally:
        if tmp is not None:
            tmp.cleanup()
    if not imported:
        raise ValueError("No valid acceptance artifacts found to import")
    receipt_path = target_dir / f"acceptance-import-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": "pass",
        "createdAt": created_at,
        "profile": profile.name,
        "source": str(source_path),
        "targetDir": str(target_dir),
        "importedCount": len(imported),
        "evidenceImportedCount": len(imported_evidence),
        "skippedCount": len(skipped),
        "imported": imported,
        "importedEvidence": imported_evidence,
        "skipped": skipped,
        "receiptPath": str(receipt_path),
    }
    write_json(receipt_path, result)
    return result
