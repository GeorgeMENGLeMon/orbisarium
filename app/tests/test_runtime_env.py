from __future__ import annotations

import os
from pathlib import Path

from getinfo.runtime.env import load_runtime_env_files, provider_credential_readiness


def test_runtime_env_loader_reads_secret_env_without_returning_values(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / "getinformation.env"
    env_file.write_text(
        "\n".join(
            [
                "CPA_API_KEY=secret-cpa",
                "CPA_BASE_URL=https://cpa.example/v1",
                "BRAVE_SEARCH_API_KEY=secret-brave",
                "GEMINI_API_KEY=secret-gemini",
                "OPENAI_API_KEY=secret-openai",
            ]
        ),
        encoding="utf-8",
    )
    for key in [
        "CPA_API_KEY",
        "CPA_BASE_URL",
        "BRAVE_SEARCH_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
    ]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GETINFO_ENV_FILE", str(env_file))

    result = load_runtime_env_files(repo_root=tmp_path)
    readiness = provider_credential_readiness(repo_root=tmp_path)

    assert readiness == {"cpa": True, "openai": True, "gemini": True, "brave": True}
    assert result["loadedPathCount"] >= 1
    loaded_text = str(result)
    assert "secret-cpa" not in loaded_text
    assert "secret-brave" not in loaded_text
    assert "secret-gemini" not in loaded_text
    assert "secret-openai" not in loaded_text
    assert os.environ["CPA_API_KEY"] == "secret-cpa"


def test_runtime_env_loader_does_not_override_exported_values(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / "getinformation.env"
    env_file.write_text("CPA_API_KEY=file-secret\nCPA_BASE_URL=https://file.example/v1\n", encoding="utf-8")
    monkeypatch.setenv("GETINFO_ENV_FILE", str(env_file))
    monkeypatch.setenv("CPA_API_KEY", "already-exported")
    monkeypatch.delenv("CPA_BASE_URL", raising=False)

    readiness = provider_credential_readiness(repo_root=tmp_path)

    assert readiness["cpa"] is True
    assert os.environ["CPA_API_KEY"] == "already-exported"
    assert os.environ["CPA_BASE_URL"] == "https://file.example/v1"
