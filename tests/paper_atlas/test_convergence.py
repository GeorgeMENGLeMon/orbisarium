from __future__ import annotations

import importlib

import pytest


def convergence_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.convergence")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 canonical convergence is missing: {exc}")


def test_renamed_duplicate_is_zero_gain_and_reused_id_change_is_gain() -> None:
    module = convergence_module()
    first = module.canonical_claim_sha256(
        proposition="The method improves recall.",
        claim_type="fact",
        subject_refs=("paper-a",),
        evidence_receipt_sha256s=("a" * 64,),
    )
    renamed = module.canonical_claim_sha256(
        proposition="  The   method improves recall. ",
        claim_type="fact",
        subject_refs=("paper-a",),
        evidence_receipt_sha256s=("a" * 64,),
    )
    changed = module.canonical_claim_sha256(
        proposition="The method improves precision.",
        claim_type="fact",
        subject_refs=("paper-a",),
        evidence_receipt_sha256s=("a" * 64,),
    )
    assert first == renamed
    assert first != changed


def test_two_zero_gain_rounds_require_no_critical_gap() -> None:
    module = convergence_module()
    state = module.ConvergenceState.empty()
    snapshot = module.SemanticRoundSnapshot.create(
        round_no=1,
        high_confidence_relation_sha256s=(),
        novel_claim_sha256s=(),
        contradiction_sha256s=(),
        experiment_blueprint_sha256s=(),
        open_critical_gap_sha256s=("b" * 64,),
        authority_receipt_sha256s=(),
    )
    state = module.record_round(state, snapshot)
    state = module.record_round(
        state,
        snapshot.model_copy(update={"round_no": 2}),
    )
    assert state.zero_gain_rounds == 2
    assert not module.has_converged(state, required_zero_gain_rounds=2)
