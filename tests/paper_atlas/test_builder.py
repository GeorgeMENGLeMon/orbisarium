from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.harness.contracts import Observation
from getinfo.paper_atlas.builder import PaperAtlasBuilder
from getinfo.paper_atlas.contracts import (
    CriticalNegativeSearchReceipt,
    FrontierInterrupt,
    digest,
)

from ._builder_support import (
    KEY,
    FakeClock,
    FakeDriver,
    FakeInputPort,
    FakeInvestigationPort,
    FakeRepository,
    NullBroker,
    OneShotCrash,
    blackboard,
    build_inputs,
    limitations_negative_receipt,
    operation_names,
    policy,
    registry,
)


def make_builder(
    tmp_path: Path,
    driver: FakeDriver,
    *,
    input_port: FakeInputPort | None = None,
    repository: FakeRepository | None = None,
    board=None,
    model_registry=None,
    clock: FakeClock | None = None,
    investigation_port=None,
    gateway_crash_hook=None,
) -> tuple[PaperAtlasBuilder, FakeRepository]:
    repository = repository or FakeRepository()
    builder = PaperAtlasBuilder(
        state_dir=tmp_path / "builder",
        gateway_state_dir=tmp_path / "gateway",
        blackboard=board or blackboard(tmp_path / "blackboard"),
        model_registry=model_registry or registry(driver),
        tool_broker=NullBroker(),
        input_port=input_port or FakeInputPort(build_inputs()),
        repository=repository,
        integrity_key=KEY,
        clock=clock or FakeClock(),
        investigation_port=investigation_port,
        gateway_crash_hook=gateway_crash_hook,
    )
    return builder, repository


def test_one_capable_model_executes_all_cognitive_operations(tmp_path: Path) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert set(receipt.completed_operations) == set(operation_names())
    assert {call.model_id for call in receipt.model_calls} == {
        "fixture:gpt-5.6-pro-fixture"
    }
    assert receipt.independent_model_count == 1
    assert receipt.source_independence_count == 2
    assert driver.operation_calls["targeted_research"] == 2
    assert receipt.zero_gain_rounds == 2
    assert len(repository.saved) == 1
    dependency_hashes = {
        item["dependency_type"]: item["artifact_sha256"]
        for item in repository.saved[0].build_receipts
        if item.get("kind") == "authoritative_dependency"
    }
    assert dependency_hashes == {
        item.dependency_type: item.artifact_sha256
        for item in receipt.dependency_receipts
    }


def test_missing_critical_method_or_results_blocks_before_model_invocation(
    tmp_path: Path,
) -> None:
    for missing in ("method", "results"):
        case = tmp_path / missing
        driver = FakeDriver()
        board = blackboard(
            case / "blackboard",
            include_method=missing != "method",
            include_results=missing != "results",
        )
        builder, repository = make_builder(case, driver, board=board)

        receipt = builder.build("dossier-paper", "paper-focus", policy())

        assert receipt.status == "blocked_missing_evidence"
        assert any(missing in blocker for blocker in receipt.blockers)
        assert driver.calls == 0
        assert repository.saved == []


def test_one_source_repetition_cannot_complete_validated(tmp_path: Path) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(
        tmp_path,
        driver,
        board=blackboard(tmp_path / "blackboard", source_count=1),
    )

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "blocked_source_independence"
    assert receipt.source_independence_count == 1
    assert repository.saved == []


def test_uncited_unrelated_source_cannot_inflate_source_independence(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    board = blackboard(tmp_path / "blackboard", source_count=1)
    board.append_observation(
        Observation(
            "dossier-paper",
            "obs-unrelated",
            ("ev-unrelated",),
            "chunk-unrelated",
            "An unrelated page that the model never cites.",
            "https://unrelated.example/no-bearing-on-the-paper",
        )
    )
    builder, repository = make_builder(tmp_path, driver, board=board)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "blocked_source_independence"
    assert receipt.source_independence_count == 1
    assert repository.saved == []


def test_foreign_nested_evidence_is_rejected(tmp_path: Path) -> None:
    driver = FakeDriver(foreign_evidence_operation="novelty_analysis")
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "failed_quality_gate"
    assert "evidence_outside_context" in receipt.blockers
    assert repository.saved == []


def test_malformed_nested_operation_output_fails_quality_gate(
    tmp_path: Path,
) -> None:
    driver = FakeDriver(malformed_operation="ancestry_analysis")
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "failed_quality_gate"
    assert "malformed_operation_output" in receipt.blockers
    assert repository.saved == []


def test_frontier_interrupt_resumes_without_repeating_completed_calls(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(tmp_path, driver)

    interrupted = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(),
        frontier_interrupt=FrontierInterrupt(
            after_operation="ancestry_analysis",
            reason="frontier_probe",
        ),
    )
    calls_at_interrupt = driver.calls
    resumed = builder.build("dossier-paper", "paper-focus", policy())

    assert interrupted.status == "interrupted"
    assert calls_at_interrupt == 3
    assert resumed.status == "completed_validated"
    assert driver.calls == 12
    assert len(repository.saved) == 1
    assert resumed.checkpoint_identity == interrupted.checkpoint_identity


def test_exact_retry_reuses_terminal_receipt_without_new_model_cost(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(tmp_path, driver)

    first = builder.build("dossier-paper", "paper-focus", policy())
    call_count = driver.calls
    second = builder.build("dossier-paper", "paper-focus", policy())

    assert first.receipt_sha256 == second.receipt_sha256
    assert driver.calls == call_count
    assert len(repository.saved) == 1


def test_new_external_frontier_evidence_creates_successor_build(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    board = blackboard(tmp_path / "blackboard")
    builder, repository = make_builder(tmp_path, driver, board=board)

    first = builder.build("dossier-paper", "paper-focus", policy())
    board.append_observation(
        Observation(
            "dossier-paper",
            "obs-new-frontier",
            ("ev-new-frontier",),
            "chunk-new-frontier",
            "A newly captured external result changes the research frontier.",
            "https://evaluation.example/new-result",
        )
    )
    successor = builder.build("dossier-paper", "paper-focus", policy())

    assert first.status == "completed_validated"
    assert successor.status == "completed_validated"
    assert successor.build_id != first.build_id
    assert successor.blackboard_sequence > first.blackboard_sequence
    assert driver.calls == 24
    assert len(repository.saved) == 2


def test_unresolved_focal_identity_and_rejected_opportunity_never_promote(
    tmp_path: Path,
) -> None:
    unresolved_driver = FakeDriver()
    unresolved_inputs = FakeInputPort(
        build_inputs(unresolved_identity_ids=("paper-focus",))
    )
    unresolved_builder, unresolved_repo = make_builder(
        tmp_path / "unresolved",
        unresolved_driver,
        input_port=unresolved_inputs,
    )

    unresolved = unresolved_builder.build(
        "dossier-paper", "paper-focus", policy()
    )

    assert unresolved.status == "blocked_unresolved_identity"
    assert unresolved_driver.calls == 0
    assert unresolved_repo.saved == []

    rejected_driver = FakeDriver(graph_update_operation="opportunity_analysis")
    rejected_inputs = FakeInputPort(
        build_inputs(rejected_opportunity_ids=("opportunity-rejected",))
    )
    rejected_builder, rejected_repo = make_builder(
        tmp_path / "rejected",
        rejected_driver,
        input_port=rejected_inputs,
    )

    rejected = rejected_builder.build(
        "dossier-paper", "paper-focus", policy()
    )

    assert rejected.status == "failed_quality_gate"
    assert "rejected_dependency_promotion" in rejected.blockers
    assert rejected_repo.saved == []


def test_bounded_research_adds_evidence_then_requires_two_zero_gain_rounds(
    tmp_path: Path,
) -> None:
    driver = FakeDriver(targeted_first_round_child=True)
    investigation = FakeInvestigationPort()
    builder, repository = make_builder(
        tmp_path,
        driver,
        investigation_port=investigation,
    )

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert investigation.calls == 1
    assert driver.operation_calls["targeted_research"] == 3
    assert receipt.zero_gain_rounds == 2
    assert receipt.blackboard_sequence == 5
    assert receipt.unresolved_critical_gaps == ()
    assert receipt.investigation_receipts[0].new_evidence_ids == (
        "ev-investigation-1",
    )
    assert len(repository.saved) == 1


def test_resume_keeps_internal_investigation_evidence_in_same_build(
    tmp_path: Path,
) -> None:
    driver = FakeDriver(targeted_first_round_child=True)
    investigation = FakeInvestigationPort()
    builder, repository = make_builder(
        tmp_path,
        driver,
        investigation_port=investigation,
    )

    interrupted = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(),
        frontier_interrupt=FrontierInterrupt(
            after_operation="targeted_research",
            reason="inspect_new_evidence",
        ),
    )
    resumed = builder.build("dossier-paper", "paper-focus", policy())

    assert interrupted.status == "interrupted"
    assert interrupted.blackboard_sequence == 5
    assert resumed.status == "completed_validated"
    assert resumed.build_id == interrupted.build_id
    assert driver.calls == 13
    assert investigation.calls == 1
    assert len(repository.saved) == 1


def test_explicit_two_source_negative_search_can_cover_missing_limitations(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    inputs = FakeInputPort(
        build_inputs(
            critical_chunks={
                "abstract_problem": "chunk-abstract",
                "method_architecture": "chunk-method",
                "evaluation_results": "chunk-results",
            },
            negative_search_receipts=(limitations_negative_receipt(),),
        )
    )
    builder, repository = make_builder(
        tmp_path,
        driver,
        input_port=inputs,
        board=blackboard(
            tmp_path / "blackboard",
            include_limitations=False,
        ),
    )

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert driver.calls == 12
    assert len(repository.saved) == 1


def test_negative_search_requires_independent_source_domains() -> None:
    payload = {
        "role": "limitations",
        "query": "focal paper limitations",
        "source_refs": (
            "https://papers.example/focal",
            "https://papers.example/focal?mirror=1",
        ),
        "searched_at": "2026-07-11T00:00:00Z",
        "status": "explicit_negative_search",
    }

    with pytest.raises(ValueError, match="two independent source refs"):
        CriticalNegativeSearchReceipt(
            **payload,
            receipt_sha256=digest(payload),
        )


def test_critical_contradiction_blocks_even_after_model_declares_completion(
    tmp_path: Path,
) -> None:
    driver = FakeDriver(
        critical_contradiction_operation="skeptical_critique"
    )
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "blocked_critical_contradiction"
    assert "critical_contradiction" in receipt.blockers
    assert repository.saved == []


def test_crash_after_provider_success_recovers_without_duplicate_call(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    board = blackboard(tmp_path / "blackboard")
    input_port = FakeInputPort(build_inputs())
    repository = FakeRepository()
    crash = OneShotCrash("after_model_success_before_completion")
    crashing, _ = make_builder(
        tmp_path,
        driver,
        board=board,
        input_port=input_port,
        repository=repository,
        gateway_crash_hook=crash,
    )

    with pytest.raises(SystemExit, match="after_model_success"):
        crashing.build("dossier-paper", "paper-focus", policy())

    resumed, _ = make_builder(
        tmp_path,
        driver,
        board=board,
        input_port=input_port,
        repository=repository,
    )
    receipt = resumed.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert driver.calls == 12
    assert len(repository.saved) == 1


def test_tampered_resume_journal_fails_closed(tmp_path: Path) -> None:
    driver = FakeDriver()
    builder, _ = make_builder(tmp_path, driver)
    interrupted = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(),
        frontier_interrupt=FrontierInterrupt(
            after_operation="ancestry_analysis",
            reason="tamper_test",
        ),
    )
    assert interrupted.status == "interrupted"
    journal = next((tmp_path / "builder" / "builds").glob("*/journal.jsonl"))
    lines = journal.read_text(encoding="utf-8").splitlines()
    event = json.loads(lines[0])
    event["payload"]["input_sha256"] = "0" * 64
    lines[0] = json.dumps(event, sort_keys=True, separators=(",", ":"))
    journal.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="journal HMAC"):
        builder.build("dossier-paper", "paper-focus", policy())


def test_unresolved_critical_gap_cannot_converge_by_model_declaration(
    tmp_path: Path,
) -> None:
    driver = FakeDriver(persistent_targeted_gap=True)
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(max_research_rounds=3),
    )

    assert receipt.status == "blocked_non_converged"
    assert "research_did_not_converge" in receipt.blockers
    assert receipt.unresolved_critical_gaps == (
        "critical:unresolved_external_eval",
    )
    assert driver.operation_calls["targeted_research"] == 3
    assert repository.saved == []


def test_model_cost_budget_is_a_hard_limit(tmp_path: Path) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(tmp_path, driver)

    receipt = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(
            max_model_cost_usd=0.05,
            max_cost_per_call_usd=0.02,
        ),
    )

    assert receipt.status == "blocked_budget"
    assert receipt.cumulative_model_cost_usd <= 0.05
    assert repository.saved == []
