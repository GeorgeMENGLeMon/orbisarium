from __future__ import annotations

import json
import re
import shutil
import tarfile
from pathlib import Path
from typing import Any

from getinfo.utils import utc_now, write_json


SECRET_MARKERS = (
    "BEGIN OPENSSH PRIVATE KEY",
    "BEGIN RSA PRIVATE KEY",
    "BEGIN EC PRIVATE KEY",
    "BEGIN DSA PRIVATE KEY",
    "PRIVATE KEY SHOULD NOT APPEAR",
)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"expected JSON object in {path}")
    return payload


def _latest_next_action(repo: Path) -> Path:
    candidates = sorted((repo / "artifacts" / "deployment").glob("deployment-next-action-*.json"))
    if not candidates:
        raise FileNotFoundError("no deployment-next-action-*.json artifact found")
    return candidates[-1]


def _safe_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    for marker in SECRET_MARKERS:
        if marker in text:
            raise ValueError(f"refusing to package secret-looking material from {path}")
    return text


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _copy_if_present(source: str, dest: Path, label: str) -> dict[str, Any]:
    if not source:
        return {"label": label, "status": "missing", "source": "", "path": ""}
    source_path = Path(source).expanduser()
    if not source_path.is_file():
        return {"label": label, "status": "missing", "source": str(source_path), "path": ""}
    text = _safe_text(source_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    mode = source_path.stat().st_mode & 0o777
    if mode:
        dest.chmod(mode)
    return {"label": label, "status": "included", "source": str(source_path), "path": str(dest)}


def _env_template(next_action: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Fill these values before running the operator sequence.",
        "# Keep this file local. Do not commit it.",
    ]
    for item in next_action.get("azureProvisionInputs", []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        if not name:
            continue
        lines.append(f"export {name}={value if item.get('status') == 'provided' else ''}")
    for item in next_action.get("requiredExternalInputs", []):
        if not isinstance(item, dict):
            continue
        env_names = item.get("envNames") if isinstance(item.get("envNames"), list) else []
        if not env_names:
            continue
        name = str(env_names[0])
        value = str(item.get("value") or "")
        lines.append(f"export {name}={value}")
    return "\n".join(lines).rstrip() + "\n"


def _readme(next_action: dict[str, Any], included: list[dict[str, Any]]) -> str:
    sequence = next_action.get("operatorSequence") if isinstance(next_action.get("operatorSequence"), list) else []
    steps = "\n".join(
        f"{index}. `{step.get('id')}` on `{step.get('runOn')}`\n\n```bash\n{step.get('command') or ''}\n```"
        for index, step in enumerate(sequence, start=1)
        if isinstance(step, dict)
    ) or "No operator sequence was present."
    included_lines = "\n".join(
        f"- `{item.get('label')}`: `{item.get('status')}` `{item.get('path')}`"
        for item in included
    )
    return f"""# GetInformation Deployment Operator Pack

This pack is a handoff bundle for provisioning and proving a real VPS deployment.
It is not deployment proof by itself.

## Status

- Next action status: `{next_action.get('status')}`
- Missing evidence: `{next_action.get('missingEvidenceId')}`
- Proof status: `{next_action.get('proofStatus')}`

## Included Files

{included_lines}

## Environment

Fill `env.template` and source your local copy before running commands.

```bash
source env.template
```

## Operator Sequence

{steps}

## Completion Gate

The goal can advance only after imported real remote artifacts exist and:

```bash
python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev --repo-root {next_action.get('repo')}
python3 scripts/goal_loop_status.py
```
"""


def _tar_pack(pack_dir: Path) -> Path:
    tar_path = pack_dir.with_suffix(".tar.gz")
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(pack_dir, arcname=pack_dir.name)
    return tar_path


def _scan_pack(pack_dir: Path) -> list[str]:
    findings: list[str] = []
    for path in pack_dir.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for marker in SECRET_MARKERS:
            if marker in text:
                findings.append(str(path.relative_to(pack_dir)))
    return findings


def create_deployment_operator_pack(
    *,
    repo_root: str | Path,
    next_action_path: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    created_at = timestamp or utc_now()
    next_path = Path(next_action_path).expanduser() if next_action_path else _latest_next_action(repo)
    if not next_path.is_absolute():
        next_path = repo / next_path
    next_action = _load_json(next_path)
    stamp = _artifact_stamp(created_at)
    pack_dir = repo / "artifacts" / "deployment" / f"deployment-operator-pack-{stamp}"
    if pack_dir.exists():
        shutil.rmtree(pack_dir)
    pack_dir.mkdir(parents=True)

    included: list[dict[str, Any]] = []
    included.append(_copy_if_present(str(next_path), pack_dir / "deployment-next-action.json", "next_action_json"))
    included.append(_copy_if_present(str(next_action.get("markdownPath") or ""), pack_dir / "deployment-next-action.md", "next_action_markdown"))
    included.append(_copy_if_present(str(next_action.get("azureProvisionRunbookPath") or ""), pack_dir / "azure-provision.sh", "azure_provision_runbook"))
    included.append(_copy_if_present(str(next_action.get("cloudInitPath") or ""), pack_dir / "cloud-init.yaml", "cloud_init"))
    included.append(_copy_if_present(str(next_action.get("shellRunbookPath") or ""), pack_dir / "remote-deploy.sh", "remote_deploy_runbook"))

    public_key = str(next_action.get("publicSshKey") or "").strip()
    public_key_path = ""
    if public_key:
        public_key_path = str(pack_dir / "public-ssh-key.pub")
        _write_text(Path(public_key_path), public_key + "\n")
        included.append({"label": "public_ssh_key", "status": "included", "source": str(next_action.get("publicSshKeyPath") or ""), "path": public_key_path})
    else:
        included.append({"label": "public_ssh_key", "status": "missing", "source": "", "path": ""})

    _write_text(pack_dir / "env.template", _env_template(next_action))
    _write_text(pack_dir / "operator-sequence.json", json.dumps(next_action.get("operatorSequence") or [], ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    _write_text(pack_dir / "README.md", _readme(next_action, included))

    secret_findings = _scan_pack(pack_dir)
    status = "fail" if secret_findings else "ready_for_operator"
    tar_path = pack_dir.with_suffix(".tar.gz") if status != "fail" else None
    manifest = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "repo": str(repo),
        "nextActionPath": str(next_path),
        "packDir": str(pack_dir),
        "tarPath": str(tar_path or ""),
        "included": included,
        "secretScan": {
            "status": "pass" if not secret_findings else "fail",
            "findings": secret_findings,
        },
        "operatorSequenceCount": len(next_action.get("operatorSequence") or []),
        "missingEvidenceId": str(next_action.get("missingEvidenceId") or ""),
        "proofStatus": "not_proof",
    }
    write_json(pack_dir / "manifest.json", manifest)
    if tar_path is not None:
        _tar_pack(pack_dir)
    return manifest
