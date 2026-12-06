from __future__ import annotations

import pytest


TEST_GOLDEN_INTEGRITY_KEY = "getinfo-golden-tests-integrity-key-v1"


@pytest.fixture(autouse=True)
def _golden_integrity_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", TEST_GOLDEN_INTEGRITY_KEY)
