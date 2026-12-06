from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from getinfo.paper_atlas.builder import PaperAtlasBuilder

from ._builder_support import (
    KEY,
    FakeClock,
    FakeDriver,
    FakeInputPort,
    FakeRepository,
    NullBroker,
    blackboard,
    build_inputs,
    policy,
    registry,
)


def make_builder(
    tmp_path: Path,
    *drivers: FakeDriver,
) -> tuple[PaperAtlasBuilder, FakeRepository]:
    repository = FakeRepository()
    return (
        PaperAtlasBuilder(
            state_dir=tmp_path / "builder",
            gateway_state_dir=tmp_path / "gateway",
            blackboard=blackboard(tmp_path / "blackboard"),
            model_registry=registry(*drivers),
            tool_broker=NullBroker(),
            input_port=FakeInputPort(build_inputs()),
            repository=repository,
            integrity_key=KEY,
            clock=FakeClock(),
        ),
        repository,
    )


def test_second_available_model_is_not_substituted_mid_build(
    tmp_path: Path,
) -> None:
    primary = FakeDriver()
    secondary = FakeDriver(provider="secondary", model="secondary-model")
    builder, _ = make_builder(tmp_path, primary, secondary)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert primary.calls == 12
    assert secondary.calls == 0
    assert receipt.pinned_model_route.provider == "fixture"
    assert receipt.pinned_model_route.model == "gpt-5.6-pro-fixture"


def test_provider_failure_blocks_without_model_substitution(tmp_path: Path) -> None:
    primary = FakeDriver(fail_after_calls=2)
    secondary = FakeDriver(provider="secondary", model="secondary-model")
    builder, repository = make_builder(tmp_path, primary, secondary)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "blocked_model_unavailable"
    assert primary.calls == 3
    assert secondary.calls == 0
    assert repository.saved == []


def test_unavailable_model_blocks_before_cognitive_calls(tmp_path: Path) -> None:
    unavailable = FakeDriver(health="unavailable")
    builder, repository = make_builder(tmp_path, unavailable)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "blocked_model_unavailable"
    assert unavailable.calls == 0
    assert repository.saved == []


def test_provider_response_cannot_silently_change_the_pinned_model(
    tmp_path: Path,
) -> None:
    primary = FakeDriver(response_model_override="hidden-fallback-model")
    secondary = FakeDriver(provider="secondary", model="secondary-model")
    builder, repository = make_builder(tmp_path, primary, secondary)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "failed_quality_gate"
    assert "pinned_model_identity_mismatch" in receipt.blockers
    assert primary.calls == 1
    assert secondary.calls == 0
    assert repository.saved == []


def test_concurrent_identical_builds_coalesce(tmp_path: Path) -> None:
    driver = FakeDriver()
    builder, repository = make_builder(tmp_path, driver)

    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = tuple(
            pool.map(
                lambda _index: builder.build(
                    "dossier-paper", "paper-focus", policy()
                ),
                range(2),
            )
        )

    assert {receipt.receipt_sha256 for receipt in receipts}.__len__() == 1
    assert driver.calls == 12
    assert len(repository.saved) == 1


def test_deterministic_input_and_response_replay_hashes(tmp_path: Path) -> None:
    first_driver = FakeDriver()
    second_driver = FakeDriver()
    first, _ = make_builder(tmp_path / "first", first_driver)
    second, _ = make_builder(tmp_path / "second", second_driver)

    left = first.build("dossier-paper", "paper-focus", policy())
    right = second.build("dossier-paper", "paper-focus", policy())

    assert left.build_id == right.build_id
    assert left.input_sha256 == right.input_sha256
    assert left.response_replay_sha256 == right.response_replay_sha256
    assert left.receipt_sha256 == right.receipt_sha256


def test_each_operation_call_declares_its_own_nested_output_schema(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    builder, _ = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    for request in driver.requests:
        operation = request.agent_id.removeprefix("paper_atlas.")
        payload_schema = request.output_schema["properties"]["payload"]
        assert payload_schema["properties"]["operation_id"]["const"] == operation
        assert set(payload_schema["required"]) >= {
            "operation_id",
            "status",
            "claims",
            "evidence_ids",
            "graph_updates",
            "operation_payload",
        }
        assert payload_schema["properties"]["operation_payload"]["required"]


def test_prior_operations_are_bound_as_analysis_state_not_new_evidence(
    tmp_path: Path,
) -> None:
    driver = FakeDriver()
    builder, _ = make_builder(tmp_path, driver)

    receipt = builder.build("dossier-paper", "paper-focus", policy())

    assert receipt.status == "completed_validated"
    assert '"child_results":[]' in driver.requests[0].prompt
    assert '"result_type":"paper_atlas_analysis_state"' in driver.requests[1].prompt
    assert "paper_walkthrough" in driver.requests[1].prompt
    assert receipt.source_independence_count == 2
