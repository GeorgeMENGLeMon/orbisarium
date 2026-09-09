from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import Observation


def outbox_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.investigation_outbox")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 investigation outbox is missing: {exc}")


def test_mismatch_before_prepare_mutates_nothing(tmp_path: Path) -> None:
    module = outbox_module()
    board = ResearchBlackboard(tmp_path / "board")
    before = board.snapshot("dossier").sequence_no
    observation = Observation(
        "dossier",
        "obs-1",
        ("ev-1",),
        "chunk-1",
        "Captured text",
        "https://source.example/item",
    )
    with pytest.raises(ValueError, match="evidence"):
        module.prepare_import_plan(
            build_id="build",
            operation_key="missing_evidence_search",
            request_sha256="a" * 64,
            investigation_receipt_sha256="b" * 64,
            before_frontier=module.BlackboardFrontier(
                sequence_no=before, snapshot_sha256="c" * 64
            ),
            observations=(
                module.AuthoritativeObservation.create(
                    observation=observation,
                    evidence_receipt_sha256s=("d" * 64,),
                    source_content_sha256="e" * 64,
                    canonical_source_identity_sha256="f" * 64,
                ),
            ),
            expected_new_evidence_ids=("ev-other",),
            resolved_gap_sha256s=(),
        )
    assert board.snapshot("dossier").sequence_no == before


def test_prepared_import_replays_without_duplicate_observation(tmp_path: Path) -> None:
    module = outbox_module()
    board = ResearchBlackboard(tmp_path / "board")
    observation = Observation(
        "dossier",
        "obs-1",
        ("ev-1",),
        "chunk-1",
        "Captured text",
        "https://source.example/item",
    )
    authoritative = module.AuthoritativeObservation.create(
        observation=observation,
        evidence_receipt_sha256s=("d" * 64,),
        source_content_sha256="e" * 64,
        canonical_source_identity_sha256="f" * 64,
    )
    plan = module.prepare_import_plan(
        build_id="build",
        operation_key="missing_evidence_search",
        request_sha256="a" * 64,
        investigation_receipt_sha256="b" * 64,
        before_frontier=module.frontier_for(board, "dossier"),
        observations=(authoritative,),
        expected_new_evidence_ids=("ev-1",),
        resolved_gap_sha256s=(),
    )
    first = module.apply_import_plan(plan, board=board, dossier_id="dossier")
    second = module.apply_import_plan(plan, board=board, dossier_id="dossier")
    assert first.applied_sequences == second.applied_sequences
    assert board.snapshot("dossier").sequence_no == 1
