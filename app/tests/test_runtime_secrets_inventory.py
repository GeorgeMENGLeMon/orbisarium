from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.secrets_inventory import run_secrets_inventory


def test_secrets_inventory_reports_presence_without_values(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(
        "\n".join(
            [
                'CPA_API_KEY="secret-cpa-value"',
                "BRAVE_SEARCH_API_KEY=secret-brave-value",
                "FEISHU_WEBHOOK_URL=https://example.invalid/hook/secret",
                "",
            ]
        ),
        encoding="utf-8",
    )
    env_file.chmod(0o600)

    result = run_secrets_inventory(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        require_ai=True,
        require_search=True,
        require_notifications=True,
        timestamp="2026-06-12T08:09:10Z",
    )

    assert result["status"] == "pass"
    assert result["artifactPath"].endswith("artifacts/security/secrets-inventory-20260612T080910Z.json")
    serialized = json.dumps(result, ensure_ascii=False)
    assert "secret-cpa-value" not in serialized
    assert "secret-brave-value" not in serialized
    assert "hook/secret" not in serialized
    checks = {item["key"]: item for item in result["items"]}
    assert checks["CPA_API_KEY"]["present"] is True
    assert checks["BRAVE_SEARCH_API_KEY"]["present"] is True
    assert checks["FEISHU_WEBHOOK_URL"]["present"] is True
    artifact = Path(result["artifactPath"])
    assert artifact.exists()
    assert "secret-cpa-value" not in artifact.read_text(encoding="utf-8")


def test_secrets_inventory_fails_when_required_group_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    (runtime / "secrets" / "env").mkdir(parents=True)

    result = run_secrets_inventory(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        require_ai=True,
        require_search=True,
        timestamp="2026-06-12T08:09:10Z",
    )

    assert result["status"] == "fail"
    groups = {group["id"]: group for group in result["requiredGroups"]}
    assert groups["ai_runtime"]["status"] == "fail"
    assert groups["search"]["status"] == "fail"


def test_secrets_inventory_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/runtime_secrets_inventory.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--require-ai" in result.stdout
    assert "--require-search" in result.stdout
