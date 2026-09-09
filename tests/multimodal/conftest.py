from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import pytest


@pytest.fixture(scope="session", autouse=True)
def durable_multimodal_clock_authority(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    signing_key = secrets.token_hex(32)
    ledger_path = (
        tmp_path_factory.mktemp("multimodal-clock-authority")
        / "ledger.jsonl"
    )
    key_name = "GETINFO_MULTIMODAL_CLOCK_SIGNING_KEY"
    path_name = "GETINFO_MULTIMODAL_CLOCK_LEDGER_PATH"
    prior_key = os.environ.get(key_name)
    prior_path = os.environ.get(path_name)
    os.environ[key_name] = signing_key
    os.environ[path_name] = str(ledger_path)

    from getinfo.multimodal import clock_authority

    reset = getattr(
        clock_authority,
        "_reset_clock_authority_for_tests",
        None,
    )
    if callable(reset):
        reset()
    yield
    if callable(reset):
        reset()
    if prior_key is None:
        os.environ.pop(key_name, None)
    else:
        os.environ[key_name] = prior_key
    if prior_path is None:
        os.environ.pop(path_name, None)
    else:
        os.environ[path_name] = prior_path
