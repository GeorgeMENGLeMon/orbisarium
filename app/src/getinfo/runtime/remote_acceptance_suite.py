from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.deployment_proof import verify_deployment_proof
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.remote_vps_deploy import Runner, run_remote_vps_deploy
from getinfo.runtime.remote_vps_acceptance import run_remote_vps_acceptance
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return timestamp.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _proof_complete(result: dict[str, Any]) -> bool:
    proof = result.get("proofVerification") if isinstance(result.get("proofVerification"), dict) else {}
    return proof.get("status") == "pass" and proof.get("completeProof") is True


def _missing_remote_proof(result: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    validation = result.get("validation") if isinstance(result.get("validation"), dict) else {}
    if validation.get("status") == "fail":
        return sorted(set(str(item) for item in validation.get("blockers", []) if item))
    if result.get("status") not in {"pass", "validation_pass"}:
        missing.extend(str(item) for item in validation.get("blockers", []) if item)
    if result.get("mode") == "validate_only":
        missing.append("remote_execution_not_run")
    if result.get("bootstrap") is None and result.get("mode") != "validate_only":
        missing.append("missing_bootstrap_receipt")
    if result.get("acceptance") is None and result.get("mode") != "validate_only":
        missing.append("missing_remote_vps_acceptance")
    if result.get("proofVerification") is None and result.get("mode") != "validate_only":
        missing.append("missing_deployment_proof_verification")
    elif result.get("mode") != "validate_only" and not _proof_complete(result):
        missing.append("incomplete_deployment_proof")
    return sorted(set(missing))


def run_remote_acceptance_suite(
    *,
    host: str,
    bundle_path: str | Path | None = None,
    repo_url: str = "",
    ssh_key: str | None = None,
    remote_repo: str = "/opt/getinformation/repo",
    remote_home: str = "/opt/getinformation",
    remote_profile: str = "vps_public",
    webui_url: str = "http://127.0.0.1:8765",
    local_profile: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_cost_guard: bool = True,
    require_ai_secrets: bool = True,
    require_search_secrets: bool = True,
    validate_only: bool = False,
    existing_remote: bool = False,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Run the full proof-oriented remote acceptance path.

    This is intentionally a thin orchestrator over `run_remote_vps_deploy`.
    It creates one stable receipt that Atlas, Codex, or a human operator can
    inspect to see whether the deployment/WebUI proof is complete.
    """

    created_at = timestamp or utc_now()
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=local_profile, env=env, repo_root=repo)
    if existing_remote:
        remote_runner = run_remote_vps_acceptance(
            host=host,
            ssh_key=ssh_key,
            remote_repo=remote_repo,
            remote_home=remote_home,
            remote_profile=remote_profile,
            webui_url=webui_url,
            local_profile=profile.name,
            env=env,
            repo_root=repo,
            include_cost_guard=include_cost_guard,
            require_ai_secrets=require_ai_secrets,
            require_search_secrets=require_search_secrets,
            validate_only=validate_only,
            runner=runner,
            timestamp=created_at,
        )
        proof = (
            verify_deployment_proof(
                profile.paths["home"] / "artifacts" / "deployment",
                profile_name=profile.name,
                env=env,
                repo_root=repo,
                timestamp=created_at,
            )
            if remote_runner.get("status") == "pass"
            else None
        )
        deploy = {
            "status": "pass" if remote_runner.get("status") == "pass" and _proof_complete({"proofVerification": proof}) else "fail",
            "mode": "existing_remote",
            "validation": remote_runner.get("validation") or {"status": "pass", "blockers": []},
            "bootstrap": {"status": "skipped_existing_remote"},
            "acceptance": {"status": remote_runner.get("status"), "receiptPath": remote_runner.get("receiptPath")},
            "remoteRunner": remote_runner,
            "proofVerification": proof,
        }
    else:
        if bundle_path is None or not repo_url:
            deploy = {
                "status": "fail",
                "mode": "deploy",
                "validation": {
                    "status": "fail",
                    "blockers": [
                        *([] if bundle_path is not None else ["missing_bundle_path"]),
                        *([] if repo_url else ["missing_repo_url"]),
                    ],
                },
                "bootstrap": None,
                "acceptance": None,
                "proofVerification": None,
            }
        else:
            deploy = run_remote_vps_deploy(
                host=host,
                bundle_path=bundle_path,
                repo_url=repo_url,
                ssh_key=ssh_key,
                remote_repo=remote_repo,
                remote_home=remote_home,
                remote_profile=remote_profile,
                webui_url=webui_url,
                local_profile=profile.name,
                env=env,
                repo_root=repo,
                include_cost_guard=include_cost_guard,
                require_ai_secrets=require_ai_secrets,
                require_search_secrets=require_search_secrets,
                validate_only=validate_only,
                runner=runner,
                timestamp=created_at,
            )
    missing = _missing_remote_proof(deploy)
    status = "pass" if deploy.get("status") == "pass" and not missing else "waiting_for_remote_proof"
    if deploy.get("status") == "fail":
        status = "fail"
    receipt_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"remote-acceptance-suite-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "mode": "validate_only" if validate_only else "remote_acceptance",
        "host": host,
        "remoteProfile": remote_profile,
        "localProfile": profile.name,
        "webuiUrl": webui_url,
        "bundlePath": str(Path(bundle_path).expanduser()) if bundle_path is not None else "",
        "existingRemote": bool(existing_remote),
        "requiredProof": [
            "remote-vps-acceptance artifact with pass status",
            "vps-acceptance artifact with vps_public profile",
            "webui-remote-acceptance artifact with vps_public profile",
            "deployment-proof-verification artifact with completeProof=true",
        ],
        "missingProof": missing,
        "deployment": deploy,
        "receiptPath": str(receipt_path),
    }
    write_json(receipt_path, result)
    return result
