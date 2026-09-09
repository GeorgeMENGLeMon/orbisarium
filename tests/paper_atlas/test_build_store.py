from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from getinfo.paper_atlas.build_state import (
    BlackboardFrontier,
    DependenciesResolved,
    new_build_state,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore


KEY = b"paper-atlas-build-store-integrity-key"


def _state():
    return new_build_state(
        build_id="build-store",
        request_sha256="a" * 64,
        dependency_sha256="b" * 64,
        policy_sha256="c" * 64,
        frontier=BlackboardFrontier(sequence_no=2, snapshot_sha256="d" * 64),
        now_utc=datetime(2026, 7, 27, tzinfo=UTC),
    )


def test_event_journal_replays_and_repairs_checkpoint(tmp_path: Path) -> None:
    store = PaperAtlasBuildStore(tmp_path, integrity_key=KEY)
    store.initialize(_state())
    updated = store.append_event(
        "build-store", DependenciesResolved(), expected_revision=0
    )
    assert updated.lifecycle == "running"
    (tmp_path / "builds/build-store/checkpoint.json").unlink()
    recovered = store.load_state("build-store")
    assert recovered == updated
    assert (tmp_path / "builds/build-store/checkpoint.json").exists()


def test_event_journal_tamper_fails_closed(tmp_path: Path) -> None:
    store = PaperAtlasBuildStore(tmp_path, integrity_key=KEY)
    store.initialize(_state())
    store.append_event("build-store", DependenciesResolved(), expected_revision=0)
    path = tmp_path / "builds/build-store/events.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    event = json.loads(lines[1])
    event["event"]["event_type"] = "route_pinned"
    lines[1] = json.dumps(event)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="HMAC"):
        store.load_state("build-store")


def test_legacy_task4_state_is_diagnostic_only(tmp_path: Path) -> None:
    path = tmp_path / "legacy.json"
    path.write_text(
        json.dumps({"state": {"schema_version": 1, "status": "completed_validated"}}),
        encoding="utf-8",
    )
    store = PaperAtlasBuildStore(tmp_path, integrity_key=KEY)
    diagnostic = store.read_legacy_diagnostic(path)
    assert diagnostic.schema_version == 1
    assert diagnostic.resumable is False
