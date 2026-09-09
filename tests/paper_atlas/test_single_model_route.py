from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from getinfo.paper_atlas.builder import PaperAtlasBuilder

from .task4_test_support import (
    KEY,
    FakeClock,
    FakeDependencyAuthority,
    FakeDriver,
    FakeRepository,
    NullBroker,
    TestEvidenceAuthority,
    blackboard,
    corroboration,
    policy,
    registry,
    request,
    _test_builder,
    utcnow,
)


def make_builder(
    tmp_path: Path,
    *drivers: FakeDriver,
) -> tuple[PaperAtlasBuilder, FakeRepository]:
    repository = FakeRepository()
    authority = drivers[0].authority
    assert all(driver.authority is authority for driver in drivers)
    return (
        _test_builder(
            state_dir=tmp_path / "builder",
            gateway_state_dir=tmp_path / "gateway",
            board=blackboard(tmp_path / "blackboard"),
            model_registry=registry(*drivers),
            tool_broker=NullBroker(),
            dependency_authority=FakeDependencyAuthority(),
            repository=repository,
            evidence_authority=authority,
            corroboration_evaluator=corroboration(authority),
            integrity_key=KEY,
            clock=FakeClock(),
            utcnow=utcnow,
        ),
        repository,
    )


def test_second_available_model_is_not_substituted_mid_build(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    primary = FakeDriver(authority=authority)
    secondary = FakeDriver(
        authority=authority,
        provider="secondary",
        model="secondary-model",
    )
    builder, _ = make_builder(tmp_path, primary, secondary)

    receipt = builder.build(request(), policy())

    assert receipt.status == "completed_validated"
    assert primary.calls == 12
    assert secondary.calls == 0
    assert receipt.pinned_model_route.provider == "fixture"
    assert receipt.pinned_model_route.model == "task4-fixture-model"


def test_retryable_provider_failure_resumes_same_pinned_route(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    primary = FakeDriver(authority=authority, fail_calls=(3,))
    secondary = FakeDriver(
        authority=authority,
        provider="secondary",
        model="secondary-model",
    )
    builder, repository = make_builder(tmp_path, primary, secondary)

    blocked = builder.build(request(), policy())
    resumed = builder.build(request(), policy())

    assert blocked.status == "retryable_blocked"
    assert blocked.blockers == ("provider_failure",)
    assert blocked.pinned_model_route.model == "task4-fixture-model"
    assert resumed.status == "completed_validated"
    assert resumed.build_id == blocked.build_id
    assert primary.calls == 13
    assert secondary.calls == 0
    assert len(resumed.attempts) == 13
    assert len(repository.saved) == 1


def test_unavailable_model_blocks_before_cognitive_calls(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    unavailable = FakeDriver(
        authority=authority,
        health="unavailable",
    )
    builder, repository = make_builder(tmp_path, unavailable)

    receipt = builder.build(request(), policy())

    assert receipt.status == "retryable_blocked"
    assert receipt.blockers == ("no_compatible_pinned_model",)
    assert receipt.pinned_model_route is None
    assert unavailable.calls == 0
    assert repository.saved == []


def test_provider_response_cannot_change_the_pinned_model(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    primary = FakeDriver(
        authority=authority,
        response_model_override="hidden-fallback-model",
    )
    secondary = FakeDriver(
        authority=authority,
        provider="secondary",
        model="secondary-model",
    )
    builder, repository = make_builder(tmp_path, primary, secondary)

    receipt = builder.build(request(), policy())

    assert receipt.status == "failed_quality_gate"
    assert receipt.blockers == ("pinned_model_identity_mismatch",)
    assert receipt.attempts[0].parse_status == "provider_blocked"
    assert receipt.blocker_attempt_bindings[0].attempt_id == (
        receipt.attempts[0].attempt_id
    )
    assert primary.calls == 1
    assert secondary.calls == 0
    assert repository.saved == []


def test_concurrent_identical_builds_coalesce(tmp_path: Path) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, repository = make_builder(tmp_path, driver)

    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = tuple(
            pool.map(
                lambda _index: builder.build(request(), policy()),
                range(2),
            )
        )

    assert len({receipt.receipt_sha256 for receipt in receipts}) == 1
    assert driver.calls == 12
    assert len(repository.saved) == 1


def test_deterministic_input_response_and_receipt_replay_hashes(
    tmp_path: Path,
) -> None:
    first_authority = TestEvidenceAuthority()
    second_authority = TestEvidenceAuthority()
    first, _ = make_builder(
        tmp_path / "first",
        FakeDriver(authority=first_authority),
    )
    second, _ = make_builder(
        tmp_path / "second",
        FakeDriver(authority=second_authority),
    )

    left = first.build(request(), policy())
    right = second.build(request(), policy())

    assert left.build_id == right.build_id
    assert left.request_sha256 == right.request_sha256
    assert left.request_replay_sha256 == right.request_replay_sha256
    assert left.response_replay_sha256 == right.response_replay_sha256
    assert left.receipt_sha256 == right.receipt_sha256


def test_each_operation_declares_its_exact_nested_json_schema(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, _ = make_builder(tmp_path, driver)

    receipt = builder.build(request(), policy())

    assert receipt.status == "completed_validated"
    assert len(driver.requests) == 12
    for model_request in driver.requests:
        operation = model_request.agent_id.removeprefix("paper_atlas.")
        schema_text = str(model_request.output_schema)
        assert operation in schema_text
        assert "operation_id" in schema_text
        assert "evidence_ids" in schema_text
        assert "additionalProperties" in schema_text


def test_prior_operations_are_analysis_state_not_source_evidence(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, _ = make_builder(tmp_path, driver)

    receipt = builder.build(request(), policy())

    assert receipt.status == "completed_validated"
    assert '"child_results":[]' in driver.requests[0].prompt
    assert '"result_type":"paper_atlas_analysis_state"' in (
        driver.requests[1].prompt
    )
    assert "paper_walkthrough" in driver.requests[1].prompt
    assert receipt.minimum_claim_source_count == 2
