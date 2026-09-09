from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import load_data, utc_now, write_json


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _latest_proposal(home: Path) -> Path | None:
    root = home / "artifacts" / "evolution" / "source-registry-promotions"
    if not root.exists():
        return None
    paths = sorted(root.glob("*.json"), key=lambda path: path.stat().st_mtime)
    return paths[-1] if paths else None


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _tier_value(raw: object) -> int:
    value = str(raw or "p2").lower()
    if value in {"1", "p0", "p0.0"}:
        return 1
    if value in {"2", "p1", "p1.0"}:
        return 2
    return 3


def _safe_status(raw: object) -> str:
    status = str(raw or "candidate").lower()
    if status == "active":
        return "probation"
    if status in {"candidate", "probation", "paused"}:
        return status
    return "candidate"


def _registry_entry(candidate: dict[str, Any], *, proposal_id: str, approval_note: str, applied_at: str) -> dict[str, Any]:
    branches = candidate.get("branches") if isinstance(candidate.get("branches"), list) else []
    tags = candidate.get("tags") if isinstance(candidate.get("tags"), list) else []
    provenance = candidate.get("provenance") if isinstance(candidate.get("provenance"), dict) else {}
    return {
        "id": str(candidate.get("id") or ""),
        "name": str(candidate.get("name") or candidate.get("id") or ""),
        "type": str(candidate.get("type") or "web"),
        "platform": str(candidate.get("platform") or "web"),
        "url": str(candidate.get("url") or ""),
        "status": _safe_status(candidate.get("status")),
        "tier": _tier_value(candidate.get("tier")),
        "branch": [str(item) for item in branches if item],
        "collector": str(candidate.get("collector") or "source_coverage"),
        "source_role": "source_universe_promoted_candidate",
        "fact_status": "candidate_source",
        "raw": {
            "source_registry_promotion": {
                "proposal_id": proposal_id,
                "applied_at": applied_at,
                "approval_note": approval_note,
                "tags": [str(item) for item in tags if item],
                "provenance": provenance,
            }
        },
    }


def apply_source_registry_promotion(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    proposal_path: str | Path | None = None,
    registry_path: str | Path | None = None,
    approval_note: str = "",
    execute: bool = False,
    limit: int | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Apply an approved source-registry promotion proposal to config.

    This function is deliberately approval-gated. In dry-run mode it writes an
    artifact with the exact candidate entries that would be added, but leaves
    config/sources-registry.yaml untouched.
    """

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    selected_proposal = Path(proposal_path).expanduser() if proposal_path is not None else _latest_proposal(profile.paths["home"])
    if selected_proposal is None or not selected_proposal.exists():
        result = {
            "schemaVersion": 1,
            "status": "blocked",
            "createdAt": created_at,
            "repo": str(repo),
            "profile": profile.name,
            "reason": "missing_source_registry_promotion_proposal",
            "proposalPath": str(selected_proposal or ""),
        }
        artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"source-registry-promotion-apply-{safe_stamp}.json"
        result["artifactPath"] = str(artifact_path)
        write_json(artifact_path, result)
        return result

    proposal = _load_json(selected_proposal)
    entries = proposal.get("candidateEntries") if isinstance(proposal.get("candidateEntries"), list) else []
    selected_entries = [entry for entry in entries[:limit] if isinstance(entry, dict) and entry.get("id")]
    effective_registry = Path(registry_path) if registry_path is not None else repo / "config" / "sources-registry.yaml"
    if not effective_registry.is_absolute():
        effective_registry = repo / effective_registry
    registry = load_data(effective_registry) if effective_registry.exists() else {"sources": []}
    sources = registry.get("sources") if isinstance(registry.get("sources"), list) else []
    existing_ids = {str(source.get("id")) for source in sources if isinstance(source, dict) and source.get("id")}
    proposal_id = str(proposal.get("proposalId") or selected_proposal.stem)
    candidate_entries = [
        _registry_entry(entry, proposal_id=proposal_id, approval_note=approval_note, applied_at=created_at)
        for entry in selected_entries
        if str(entry.get("id") or "") not in existing_ids
    ]
    skipped_existing = [str(entry.get("id")) for entry in selected_entries if str(entry.get("id") or "") in existing_ids]
    approval_ok = len(approval_note.strip()) >= 12
    checks = {
        "proposal_available": True,
        "target_type_valid": proposal.get("targetType") == "source_registry_entries",
        "requires_human_approval": proposal.get("requiresHumanApproval") is True,
        "activation_not_allowed": proposal.get("activationAllowed") is False,
        "candidate_entries_present": bool(selected_entries),
        "approval_note_present": approval_ok,
        "no_active_entries": all(entry.get("status") != "active" for entry in candidate_entries),
    }
    status = "pass" if all(checks.values()) else "blocked"
    applied = False
    backup_path = ""
    if execute and status == "pass":
        backup = effective_registry.with_suffix(effective_registry.suffix + f".bak-{safe_stamp}")
        if effective_registry.exists():
            shutil.copy2(effective_registry, backup)
            backup_path = str(backup)
        registry["sources"] = sources + candidate_entries
        effective_registry.parent.mkdir(parents=True, exist_ok=True)
        effective_registry.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        applied = True
    elif execute and not approval_ok:
        status = "blocked"

    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "repo": str(repo),
        "profile": profile.name,
        "proposalPath": str(selected_proposal),
        "proposalId": proposal_id,
        "registryPath": str(effective_registry),
        "execute": execute,
        "applied": applied,
        "backupPath": backup_path,
        "candidateEntryCount": len(candidate_entries),
        "skippedExistingCount": len(skipped_existing),
        "skippedExistingIds": skipped_existing,
        "candidateEntries": candidate_entries,
        "checks": checks,
    }
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"source-registry-promotion-apply-{safe_stamp}.json"
    result["artifactPath"] = str(artifact_path)
    write_json(artifact_path, result)
    return result
