from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.runtime.bootstrap import bootstrap_runtime


def test_bootstrap_runtime_creates_portable_dirs_and_safe_env(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    repo = tmp_path / "repo"
    env = {
        "GETINFO_HOME": str(runtime),
        "GETINFO_RUNTIME_PROFILE": "vps_public",
        "CPA_API_KEY": "must-not-be-written",
        "GETINFO_DATABASE_URL": "postgresql://user:db-password-marker@example.test/getinformation",
    }

    result = bootstrap_runtime(
        env=env,
        repo_root=repo,
        env_output_path=runtime / "secrets" / "env" / "getinformation.env",
    )

    assert result["profile"] == "vps_public"
    for key in ["home", "artifacts", "reports", "cache", "data", "secrets", "browser_profiles", "backups", "logs"]:
        assert Path(result["paths"][key]).exists()
    env_text = Path(result["env_output_path"]).read_text(encoding="utf-8")
    runtime_state = runtime / "data" / "runtime.sqlite"
    assert runtime_state.exists()
    with sqlite3.connect(runtime_state) as conn:
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='exploration_tasks'"
        ).fetchone()
    assert 'GETINFO_RUNTIME_PROFILE="vps_public"' in env_text
    assert f'GETINFO_RUNTIME_STATE_DB="{runtime / "data" / "runtime.sqlite"}"' in env_text
    assert "CPA_API_KEY" not in env_text
    assert "must-not-be-written" not in env_text
    assert "GETINFO_DATABASE_URL" not in env_text
    assert "db-password-marker" not in env_text
    assert result["capabilities"]["macos_automation"] is False
