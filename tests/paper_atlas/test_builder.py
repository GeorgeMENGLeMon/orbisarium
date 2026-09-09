from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.harness.contracts import Observation
from getinfo.paper_atlas.builder import PaperAtlasBuilder
from getinfo.paper_atlas.contracts import (
    FrontierInterrupt,
    MANDATORY_OPERATIONS,
    digest,
)
from getinfo.paper_atlas.dependencies import PaperAtlasBuildRequest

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
    dependency_snapshot,
    policy,
    registry,
    request,
    _test_builder,
    utcnow,
)


class TrustedRequestFactory:
    def __init__(self, value: PaperAtlasBuildRequest) -> None:
        self.value = value
        self.calls = 0

    def create(
        self,
        dossier_id: str,
        focal_paper_id: str,
    ) -> PaperAtlasBuildRequest:
        self.calls += 1
        if (
            dossier_id != self.value.dossier_id
            or focal_paper_id != self.value.focal_paper_id
        ):
            raise ValueError("legacy selectors do not match trusted request")
        return self.value


class OneShotCrash:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.fired = False

    def __call__(self, stage: str, call_id: str) -> None:
        del call_id
        if stage == self.stage and not self.fired:
            self.fired = True
            raise SystemExit(stage)


def make_builder(
    tmp_path: Path,
    driver: FakeDriver,
    *,
    board=None,
    repository: FakeRepository | None = None,
    dependency_authority: FakeDependencyAuthority | None = None,
    request_factory: TrustedRequestFactory | None = None,
    gateway_crash_hook=None,
) -> tuple[PaperAtlasBuilder, FakeRepository, FakeDependencyAuthority]:
    repository = repository or FakeRepository()
    dependency_authority = (
        dependency_authority or FakeDependencyAuthority()
    )
    evidence_authority = driver.authority
    builder = _test_builder(
        state_dir=tmp_path / "builder",
        gateway_state_dir=tmp_path / "gateway",
        board=board or blackboard(tmp_path / "blackboard"),
        model_registry=registry(driver),
        tool_broker=NullBroker(),
        dependency_authority=dependency_authority,
        repository=repository,
        evidence_authority=evidence_authority,
        corroboration_evaluator=corroboration(evidence_authority),
        integrity_key=KEY,
        request_factory=request_factory,
        clock=FakeClock(),
        utcnow=utcnow,
        gateway_crash_hook=gateway_crash_hook,
    )
    return builder, repository, dependency_authority


def test_typed_and_trusted_legacy_paths_share_one_terminal_build(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    trusted = TrustedRequestFactory(request())
    builder, repository, dependency_authority = make_builder(
        tmp_path,
        driver,
        request_factory=trusted,
    )

    typed = builder.build(request(), policy())
    legacy = builder.build(
        "dossier-paper",
        "paper-focus",
        policy(),
    )

    assert typed.status == legacy.status == "completed_validated"
    assert typed.receipt_sha256 == legacy.receipt_sha256
    assert set(typed.completed_operations) == set(MANDATORY_OPERATIONS)
    assert len(typed.attempts) == 12
    assert driver.calls == 12
    assert trusted.calls == 1
    assert dependency_authority.calls == 2
    assert len(repository.saved) == 1
    artifact = repository.saved[0]
    assert len(artifact.opportunity_hypotheses) == 1
    assert len(artifact.experiment_paths) == 1


def test_public_builder_rejects_unsealed_composition(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)

    with pytest.raises(
        TypeError,
        match="production composition",
    ):
        PaperAtlasBuilder(
            state_dir=tmp_path / "builder",
            gateway_state_dir=tmp_path / "gateway",
            composition=object(),
            model_registry=registry(driver),
            tool_broker=NullBroker(),
            integrity_key=KEY,
        )


def test_missing_authoritative_critical_chunk_blocks_before_model_call(
    tmp_path: Path,
) -> None:
    snapshot = dependency_snapshot()
    critical = tuple(
        item.model_copy(
            update={"chunk_ids": ("chunk-not-on-frontier",)}
        )
        if item.role == "method_architecture"
        else item
        for item in snapshot.critical_evidence
    )
    changed = snapshot.model_copy(
        update={
            "critical_evidence": critical,
            "dependency_sha256": digest(
                {
                    "prior": snapshot.dependency_sha256,
                    "critical_evidence": critical,
                }
            ),
        }
    )
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, repository, _ = make_builder(
        tmp_path,
        driver,
        dependency_authority=FakeDependencyAuthority(changed),
    )

    receipt = builder.build(request(), policy())

    assert receipt.status == "blocked_missing_evidence"
    assert "missing_evidence:critical_chunks_excluded_by_context_budget" in (
        receipt.blockers
    )
    assert driver.calls == 0
    assert repository.saved == []


def test_one_canonical_source_work_cannot_complete_validated(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    authority.receipts = {
        evidence_id: receipt.model_copy(
            update={"canonical_work_id": "one-shared-work"}
        )
        for evidence_id, receipt in authority.receipts.items()
    }
    driver = FakeDriver(authority=authority)
    builder, repository, _ = make_builder(tmp_path, driver)

    receipt = builder.build(request(), policy())

    assert receipt.status == "blocked_source_independence"
    assert receipt.minimum_claim_source_count == 1
    assert repository.saved == []


def test_malformed_output_is_terminal_and_bound_to_full_attempt_record(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(
        authority=authority,
        malformed_operation="ancestry_analysis",
    )
    builder, repository, _ = make_builder(tmp_path, driver)

    receipt = builder.build(request(), policy())

    assert receipt.status == "failed_quality_gate"
    assert receipt.blockers == ("malformed_operation_output",)
    assert receipt.attempts[-1].parse_status == "schema_invalid"
    assert receipt.blocker_attempt_bindings[0].attempt_id == (
        receipt.attempts[-1].attempt_id
    )
    persisted = builder.coordinator.store.load_attempt(
        receipt.build_id,
        receipt.attempts[-1].attempt_id,
    )
    assert persisted.record_sha256 == receipt.attempts[-1].attempt_record_sha256
    assert repository.saved == []


def test_frontier_interrupt_resumes_without_repeating_accepted_calls(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, repository, _ = make_builder(tmp_path, driver)

    interrupted = builder.build(
        request(),
        policy(),
        frontier_interrupt=FrontierInterrupt(
            after_operation="ancestry_analysis",
            reason="frontier_probe",
        ),
    )
    calls_at_interrupt = driver.calls
    resumed = builder.build(request(), policy())

    assert interrupted.status == "interrupted"
    assert calls_at_interrupt == 3
    assert resumed.status == "completed_validated"
    assert resumed.build_id == interrupted.build_id
    assert driver.calls == 12
    assert len(repository.saved) == 1


def test_new_external_frontier_creates_a_successor_build(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    board = blackboard(tmp_path / "blackboard")
    builder, repository, _ = make_builder(
        tmp_path,
        driver,
        board=board,
    )
    first = builder.build(request(), policy())
    board.append_observation(
        Observation(
            dossier_id="dossier-paper",
            observation_id="observation-new-frontier",
            evidence_ids=("ev-new-frontier",),
            chunk_id="chunk-new-frontier",
            text="New externally captured evidence.",
            source_ref="https://new.example.test/result",
        )
    )

    successor = builder.build(request(), policy())

    assert first.status == successor.status == "completed_validated"
    assert successor.build_id != first.build_id
    assert successor.predecessor_build_id == first.build_id
    assert successor.current_blackboard_sequence > (
        first.current_blackboard_sequence
    )
    assert driver.calls == 24
    assert len(repository.saved) == 2


def test_crash_after_provider_success_recovers_without_duplicate_charge(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    repository = FakeRepository()
    board = blackboard(tmp_path / "blackboard")
    crash = OneShotCrash("after_model_success_before_completion")
    crashing, _, _ = make_builder(
        tmp_path,
        driver,
        board=board,
        repository=repository,
        gateway_crash_hook=crash,
    )

    with pytest.raises(SystemExit, match="after_model_success"):
        crashing.build(request(), policy())

    resumed, _, _ = make_builder(
        tmp_path,
        driver,
        board=board,
        repository=repository,
    )
    receipt = resumed.build(request(), policy())

    assert receipt.status == "completed_validated"
    assert driver.calls == 12
    assert len(receipt.attempts) == 12
    assert len(repository.saved) == 1


def test_tampered_event_journal_fails_closed(tmp_path: Path) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, _, _ = make_builder(tmp_path, driver)
    interrupted = builder.build(
        request(),
        policy(),
        frontier_interrupt=FrontierInterrupt(
            after_operation="ancestry_analysis",
            reason="tamper_probe",
        ),
    )
    events = (
        tmp_path
        / "builder"
        / "builds"
        / interrupted.build_id
        / "events.jsonl"
    )
    rows = events.read_text(encoding="utf-8").splitlines()
    event = json.loads(rows[0])
    event["state"]["request_sha256"] = "0" * 64
    rows[0] = json.dumps(event, sort_keys=True, separators=(",", ":"))
    events.write_text("\n".join(rows) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="HMAC"):
        builder.build(request(), policy())


def test_critical_contradiction_cannot_be_overridden_by_completion(
    tmp_path: Path,
) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(
        authority=authority,
        critical_contradiction_operation="skeptical_critique",
    )
    builder, repository, _ = make_builder(tmp_path, driver)

    receipt = builder.build(request(), policy())

    assert receipt.status == "blocked_critical_contradiction"
    assert "critical_contradiction" in receipt.blockers
    assert repository.saved == []


def test_model_cost_budget_is_a_hard_limit(tmp_path: Path) -> None:
    authority = TestEvidenceAuthority()
    driver = FakeDriver(authority=authority)
    builder, repository, _ = make_builder(tmp_path, driver)

    receipt = builder.build(
        request(),
        policy(
            max_model_cost_usd=0.015,
            max_cost_per_call_usd=0.01,
        ),
    )

    assert receipt.status == "blocked_budget"
    assert receipt.charged_model_cost_usd <= 0.015
    assert repository.saved == []
