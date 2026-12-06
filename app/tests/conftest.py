from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def hotpotqa_authority_root() -> Path:
    """Opt in to checks against the private, frozen production data export."""

    configured = os.environ.get("GETINFO_TEST_HOTPOTQA_AUTHORITY_ROOT")
    if not configured:
        pytest.skip(
            "Production HotpotQA data is not bundled; set "
            "GETINFO_TEST_HOTPOTQA_AUTHORITY_ROOT to a frozen validation directory"
        )
    root = Path(configured).expanduser().resolve()
    required = (
        "hotpot_dev_distractor_v1.json",
        "hotpotqa/benchmark/manifest.json",
        "hotpotqa/benchmark/tasks.jsonl",
        "hotpotqa/benchmark/gold.jsonl",
        "hotpotqa/experiment/request.json",
    )
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        pytest.fail(f"Configured HotpotQA authority is incomplete: {', '.join(missing)}")
    return root


@pytest.fixture(autouse=True)
def isolate_getinfo_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Make every test opt in explicitly before touching a non-test runtime."""

    runtime = tmp_path / "getinfo-test-runtime"
    monkeypatch.setenv("GETINFO_ENV", "test")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "test")
    monkeypatch.setenv("GETINFO_TEST_ROOT", str(runtime))
    monkeypatch.setenv("GETINFO_AI_MODE", "off")
    monkeypatch.setenv("GETINFO_ALLOW_UNVERIFIED_PROVIDER", "1")
    for key in (
        "GETINFO_REPO",
        "GETINFO_HOME",
        "GETINFO_DATA_ROOT",
        "GETINFO_ARTIFACT_ROOT",
        "GETINFO_REPORT_ROOT",
        "GETINFO_CACHE_ROOT",
        "GETINFO_SECRET_ROOT",
        "GETINFO_BROWSER_PROFILE_ROOT",
        "GETINFO_BACKUP_ROOT",
        "GETINFO_LOG_ROOT",
        "GETINFO_RUNTIME_STATE_DB",
        "GETINFO_CAPSULE_PATH",
        "GETINFO_ENV_FILE",
        "GETINFO_DATABASE_URL",
        "GETINFO_TEST_DATABASE_URL",
        "GETINFO_DISABLE_RUNTIME_STATE",
        "GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES",
        "GETINFO_RCLONE_REMOTE",
        "GETINFO_CPA_API_KEY",
        "CPA_API_KEY",
        "GETINFO_CPA_BASE_URL",
        "CPA_BASE_URL",
        "GETINFO_CPA_MODEL",
        "CPA_MODEL",
        "GETINFO_ALLOW_TEST_PROVIDER_NETWORK",
        "OPENAI_API_KEY",
        "GETINFO_DEEPSEEK_API_KEY",
        "DEEPSEEK_API_KEY",
        "GETINFO_DEEPSEEK_BASE_URL",
        "DEEPSEEK_BASE_URL",
        "GETINFO_DEEPSEEK_MODEL",
        "GETINFO_GEMINI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "BRAVE_SEARCH_API_KEY",
        "BRAVE_API_KEY",
        "FEISHU_WEBHOOK_URL",
    ):
        monkeypatch.delenv(key, raising=False)
