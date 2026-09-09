from __future__ import annotations

import os

import pytest


_CONFIGURED_TEST_DATABASE_URL = os.environ.get("GETINFO_TEST_DATABASE_URL")


@pytest.fixture
def paper_atlas_database_url(
    isolate_getinfo_runtime: None,
    monkeypatch: pytest.MonkeyPatch,
) -> str | None:
    """Explicitly restore the opt-in PostgreSQL URL after global sanitization."""

    del isolate_getinfo_runtime
    if _CONFIGURED_TEST_DATABASE_URL:
        monkeypatch.setenv(
            "GETINFO_TEST_DATABASE_URL",
            _CONFIGURED_TEST_DATABASE_URL,
        )
    return _CONFIGURED_TEST_DATABASE_URL
