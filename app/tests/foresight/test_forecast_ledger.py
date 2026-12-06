from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import getinfo.foresight.forecasts as forecast_module
from getinfo.dossiers.models import DossierForecast
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.foresight.actions import ActionAccessClass, ActionBudget, compile_action
from getinfo.foresight.forecasts import (
    DBAPIForecastStore,
    DossierForecastLedgerAdapter,
    ForecastContractReceipt,
    ForecastEntry,
    ForecastPersistenceConflict,
    ForecastResolution,
    InMemoryForecastLedger,
    LegacyForecast,
)
from getinfo.foresight.opportunities import CausalHypothesis, OpportunityVector
from getinfo.foresight.trajectories import (
    CoverageReceipt,
    TrajectoryObservation,
    build_trajectory,
)
from getinfo.storage.migration_runner import apply_migrations


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 11, 12, 0, tzinfo=UTC)


def _canonical_digest(payload: dict[str, object]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _forecast_contract_digest(values: dict[str, object]) -> str:
    horizon = values["horizon"]
    created_at = values["created_at"]
    if (
        not isinstance(horizon, dt.datetime)
        or horizon.tzinfo is None
        or not isinstance(created_at, dt.datetime)
        or created_at.tzinfo is None
    ):
        return "0" * 64
    return _canonical_digest(
        {
            "schema": "foresight.forecast_contract.v1",
            "forecast_id": str(values["forecast_id"]).strip(),
            "root_forecast_id": str(values["root_forecast_id"]).strip(),
            "previous_revision_id": values["previous_revision_id"],
            "dossier_id": str(values["dossier_id"]).strip(),
            "snapshot_id": str(values["snapshot_id"]).strip(),
            "snapshot_sha256": str(values["snapshot_sha256"]).strip(),
            "context_receipt_sha256": str(values["context_receipt_sha256"]).strip(),
            "model_receipt_id": str(values["model_receipt_id"]).strip(),
            "hypothesis_id": str(values["hypothesis_id"]).strip(),
            "domain": str(values["domain"]).strip(),
            "statement": str(values["statement"]).strip(),
            "probability": float(values["probability"]),
            "horizon": horizon.astimezone(UTC).isoformat(),
            "created_at": created_at.astimezone(UTC).isoformat(),
            "confirmation_triggers": sorted(set(values["confirmation_triggers"])),
            "falsifiers": sorted(set(values["falsifiers"])),
            "resolution_rule": str(values["resolution_rule"]).strip(),
            "reference_class": str(values["reference_class"]).strip(),
            "base_rate": float(values["base_rate"]),
            "evidence_ids": sorted(set(values["evidence_ids"])),
            "source_ids": sorted(set(values["source_ids"])),
            "evidence_quality": float(values["evidence_quality"]),
            "outcome_kind": str(values["outcome_kind"]).strip(),
            "scoring_rule": str(values["scoring_rule"]).strip(),
        }
    )


def _operation_receipt(
    operation: str,
    payload: dict[str, object],
    *,
    receipt_id: str,
    issued_at: dt.datetime,
) -> object:
    receipt_type = getattr(forecast_module, "ForecastOperationReceipt")
    return receipt_type(
        receipt_id=receipt_id,
        operation=operation,
        payload_sha256=_canonical_digest(payload),
        verification_receipt_id=f"verify_{receipt_id}",
        status="completed_validated",
        issued_at=issued_at,
    )


def _supersession_payload(
    previous_forecast_id: str,
    values: dict[str, object],
    contract_receipt: ForecastContractReceipt,
) -> dict[str, object]:
    return {
        "schema": "foresight.forecast_supersession.v1",
        "operation": "supersede",
        "previous_forecast_id": previous_forecast_id,
        "replacement_forecast_id": values["forecast_id"],
        "root_forecast_id": values["root_forecast_id"],
        "replacement_contract_sha256": contract_receipt.contract_sha256,
    }


def _resolution_payload(
    entry: ForecastEntry,
    *,
    status: str,
    outcome: object,
    resolution_evidence_ids: tuple[str, ...],
    source_ids: tuple[str, ...],
    resolved_at: dt.datetime,
    score: float | None = None,
) -> dict[str, object]:
    assert entry.contract_receipt is not None
    scored = score
    brier_score = None
    if status != "expired_unresolved" and entry.outcome_kind == "binary":
        brier_score = round((entry.probability - float(bool(outcome))) ** 2, 12)
        scored = brier_score
    return {
        "schema": "foresight.forecast_resolution.v1",
        "operation": "resolve",
        "forecast_id": entry.forecast_id,
        "root_forecast_id": entry.root_forecast_id,
        "forecast_contract_sha256": entry.contract_receipt.contract_sha256,
        "status": status,
        "outcome": outcome,
        "resolution_evidence_ids": sorted(set(resolution_evidence_ids)),
        "source_ids": sorted(set(source_ids)),
        "resolved_at": resolved_at.astimezone(UTC).isoformat(),
        "brier_score": brier_score,
        "score": scored,
        "scoring_rule": entry.scoring_rule,
    }


class _FakePostgresTransaction:
    def __init__(self, connection: "_FakePostgresConnection") -> None:
        self.connection = connection

    def __enter__(self) -> None:
        self.connection.transaction_entries += 1
        self.connection.transaction_depth += 1

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        self.connection.transaction_depth -= 1
        self.connection.transaction_exits += 1
        return False


class _FakePostgresCursor:
    def __init__(self, connection: "_FakePostgresConnection") -> None:
        self.connection = connection
        self.description = (("id",),)
        self.rowcount = 0
        self._row: tuple[object, ...] | None = None

    def __enter__(self) -> "_FakePostgresCursor":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        self.close()
        return False

    def execute(self, statement: str, params: tuple[object, ...] = ()) -> "_FakePostgresCursor":
        self.connection.executions.append(
            (statement, params, self.connection.transaction_depth)
        )
        self.rowcount = 1 if "INSERT INTO dossier_forecasts" in statement else 0
        if "FROM research_dossiers" in statement:
            self._row = ("dossier_frontier",)
        else:
            self._row = None
        return self

    def fetchone(self) -> tuple[object, ...] | None:
        return self._row

    def fetchall(self) -> list[tuple[object, ...]]:
        return []

    def close(self) -> None:
        self.connection.cursor_closes += 1


class _FakePostgresConnection:
    def __init__(self) -> None:
        self.autocommit = True
        self.transaction_entries = 0
        self.transaction_exits = 0
        self.transaction_depth = 0
        self.commit_calls = 0
        self.rollback_calls = 0
        self.cursor_closes = 0
        self.executions: list[tuple[str, tuple[object, ...], int]] = []

    def transaction(self) -> _FakePostgresTransaction:
        return _FakePostgresTransaction(self)

    def cursor(self) -> _FakePostgresCursor:
        return _FakePostgresCursor(self)

    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1


def test_postgres_forecast_store_uses_nested_transaction_scoped_locks() -> None:
    connection = _FakePostgresConnection()
    store = DBAPIForecastStore(connection, dialect="postgres")

    with store.locked("dossier_frontier") as transaction:
        assert transaction.list_forecasts("dossier_frontier") == []
        transaction.insert_forecast(
            DossierForecast(
                id="forecast_contract_probe",
                dossier_id="dossier_frontier",
                hypothesis_id="hypothesis_intervention",
                title="Probe",
                forecast_text="Probe transaction scope.",
                horizon=NOW.isoformat(),
                status="pending",
                confidence=0.5,
                trigger_conditions=("probe",),
                disconfirming_conditions=("probe fails",),
                evidence_ids=("ev_probe",),
                version=1,
                created_at=NOW.isoformat(),
                updated_at=NOW.isoformat(),
                raw={},
            )
        )
        transaction.get_forecast("forecast_missing")
        assert connection.transaction_depth == 1

    statements = [statement for statement, _params, _depth in connection.executions]
    assert connection.transaction_entries == 1
    assert connection.transaction_exits == 1
    assert connection.commit_calls == 0
    assert connection.rollback_calls == 0
    assert all(depth == 1 for _statement, _params, depth in connection.executions)
    assert any("pg_advisory_xact_lock" in statement for statement in statements)
    assert any("FOR UPDATE" in statement for statement in statements)


def test_postgres_forecast_store_nests_inside_caller_transaction() -> None:
    connection = _FakePostgresConnection()
    store = DBAPIForecastStore(connection, dialect="postgres")

    with connection.transaction():
        with store.locked("dossier_frontier") as transaction:
            transaction.get_forecast("forecast_missing")
            assert connection.transaction_depth == 2
        assert connection.transaction_depth == 1

    assert connection.transaction_entries == 2
    assert connection.transaction_exits == 2
    assert connection.commit_calls == 0
    assert connection.rollback_calls == 0
    assert all(depth == 2 for _statement, _params, depth in connection.executions)


def test_postgres_forecast_store_delegates_rollback_to_transaction_context() -> None:
    connection = _FakePostgresConnection()
    store = DBAPIForecastStore(connection, dialect="postgres")

    with pytest.raises(RuntimeError, match="abort operation"):
        with store.locked("dossier_frontier"):
            raise RuntimeError("abort operation")

    assert connection.transaction_entries == 1
    assert connection.transaction_exits == 1
    assert connection.commit_calls == 0
    assert connection.rollback_calls == 0
    assert connection.transaction_depth == 0


def _contract_receipt(**updates: object) -> ForecastContractReceipt:
    values: dict[str, object] = {
        "receipt_id": "contract_forecast_1",
        "contract_id": "contract_frontier_binary_v1",
        "contract_sha256": "a" * 64,
        "verification_receipt_id": "model_receipt_forecast_1",
        "dossier_id": "dossier_frontier",
        "snapshot_id": "snapshot_frontier_v1",
        "snapshot_sha256": "b" * 64,
        "context_receipt_sha256": "c" * 64,
        "model_receipt_id": "model_receipt_forecast_1",
        "status": "completed_validated",
        "provider": "fixture",
        "model": "fixture-high-reasoning",
        "evidence_ids": ("ev_lab_a", "ev_lab_b", "ev_lab_c"),
        "issued_at": NOW - dt.timedelta(minutes=1),
        "critic_status": "pass",
        "fallback_used": False,
        "error_type": None,
    }
    values.update(updates)
    return ForecastContractReceipt(**values)  # type: ignore[arg-type]


def _entry(**updates: object) -> ForecastEntry:
    values: dict[str, object] = {
        "forecast_id": "forecast_intervention_v1",
        "root_forecast_id": "forecast_intervention_v1",
        "previous_revision_id": None,
        "dossier_id": "dossier_frontier",
        "snapshot_id": "snapshot_frontier_v1",
        "snapshot_sha256": "b" * 64,
        "context_receipt_sha256": "c" * 64,
        "model_receipt_id": "model_receipt_forecast_1",
        "hypothesis_id": "hypothesis_intervention",
        "statement": (
            "By 2026-08-10, at least two independent simulator projects will publish "
            "an intervention-consistency metric."
        ),
        "probability": 0.7,
        "horizon": NOW + dt.timedelta(days=30),
        "confirmation_triggers": (
            "Two independent official repositories publish the declared metric.",
        ),
        "falsifiers": (
            "Fewer than two independent repositories publish the metric by the deadline.",
        ),
        "resolution_rule": (
            "Confirm only when two repository releases are independently archived "
            "before the deadline."
        ),
        "reference_class": "Adoption of new evaluation metrics by open simulator projects",
        "base_rate": 0.42,
        "evidence_ids": ("ev_lab_a", "ev_lab_b", "ev_lab_c"),
        "source_ids": ("source_lab_a", "source_lab_b", "source_lab_c"),
        "domain": "ai_systems",
        "authoring_model": "fixture-high-reasoning",
        "contract_receipt_id": "contract_forecast_1",
        "created_at": NOW,
        "evidence_quality": 0.86,
        "outcome_kind": "binary",
        "scoring_rule": "brier",
        "authoring_status": "completed_validated",
        "fallback_used": False,
    }
    values.update(updates)
    if "contract_receipt" not in updates:
        values["contract_receipt"] = _contract_receipt(
            receipt_id=values["contract_receipt_id"],
            status=values["authoring_status"],
            dossier_id=values["dossier_id"],
            snapshot_id=values["snapshot_id"],
            snapshot_sha256=values["snapshot_sha256"],
            context_receipt_sha256=values["context_receipt_sha256"],
            model_receipt_id=values["model_receipt_id"],
            verification_receipt_id=values["model_receipt_id"],
            model=values["authoring_model"],
            evidence_ids=values["evidence_ids"],
            fallback_used=values["fallback_used"],
            contract_sha256=_forecast_contract_digest(values),
        )
    if values["previous_revision_id"] is not None and "supersession_receipt" not in updates:
        contract_receipt = values["contract_receipt"]
        assert isinstance(contract_receipt, ForecastContractReceipt)
        values["supersession_receipt"] = _operation_receipt(
            "supersede",
            _supersession_payload(
                str(values["previous_revision_id"]),
                values,
                contract_receipt,
            ),
            receipt_id=f"supersede_{values['forecast_id']}",
            issued_at=values["created_at"],  # type: ignore[arg-type]
        )
    return ForecastEntry(**values)  # type: ignore[arg-type]


def _resolve(target: object, entry: ForecastEntry, **kwargs: object) -> ForecastResolution:
    resolved_at = kwargs["resolved_at"]
    assert isinstance(resolved_at, dt.datetime)
    review_receipt_id = str(kwargs["review_receipt_id"])
    operation_receipt = kwargs.pop("operation_receipt", None)
    if operation_receipt is None:
        operation_receipt = _operation_receipt(
            "resolve",
            _resolution_payload(
                entry,
                status=str(kwargs["status"]),
                outcome=kwargs.get("outcome"),
                resolution_evidence_ids=tuple(kwargs["resolution_evidence_ids"]),
                source_ids=tuple(kwargs["source_ids"]),
                resolved_at=resolved_at,
                score=(
                    float(kwargs["score"])
                    if kwargs.get("score") is not None
                    else None
                ),
            ),
            receipt_id=review_receipt_id,
            issued_at=resolved_at,
        )
    return target.resolve(  # type: ignore[attr-defined,no-any-return]
        entry.forecast_id,
        operation_receipt=operation_receipt,
        **kwargs,
    )


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"horizon": None}, "horizon"),
        ({"confirmation_triggers": ()}, "confirmation triggers"),
        ({"falsifiers": ()}, "falsifiers"),
        ({"resolution_rule": ""}, "resolution_rule"),
        ({"evidence_ids": ()}, "evidence"),
        ({"hypothesis_id": ""}, "hypothesis_id"),
    ],
)
def test_invalid_forecast_contract_is_rejected(
    updates: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        _entry(**updates)


@pytest.mark.parametrize(
    "updates",
    [
        {"authoring_status": "completed"},
        {"authoring_status": "blocked_model_unavailable"},
        {"fallback_used": True},
        {"authoring_model": "deterministic-fallback"},
    ],
)
def test_blocked_provider_or_fallback_cannot_create_validated_forecast(
    updates: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="validated authoring"):
        _entry(**updates)


def test_validated_forecast_requires_verifiable_matching_contract_receipt() -> None:
    with pytest.raises(ValueError, match="contract receipt"):
        _entry(contract_receipt=None)
    with pytest.raises(ValueError, match="contract receipt"):
        _entry(contract_receipt=_contract_receipt(receipt_id="different_receipt"))
    with pytest.raises(ValueError, match="sha256"):
        _contract_receipt(contract_sha256="not-a-content-hash")
    with pytest.raises(ValueError, match="validated authoring"):
        _entry(contract_receipt=_contract_receipt(provider="deterministic-fallback"))


@pytest.mark.parametrize(
    "updates",
    [
        {"statement": "A materially different forecast statement."},
        {"probability": 0.31},
        {"horizon": NOW + dt.timedelta(days=60)},
        {"created_at": NOW + dt.timedelta(hours=1)},
        {"confirmation_triggers": ("A different confirmation trigger.",)},
        {"falsifiers": ("A different falsifier.",)},
        {"resolution_rule": "Resolve using a different rule."},
        {"evidence_ids": ("ev_lab_a", "ev_lab_b")},
        {"dossier_id": "dossier_other"},
        {"snapshot_id": "snapshot_other"},
        {"snapshot_sha256": "d" * 64},
        {"context_receipt_sha256": "e" * 64},
        {"model_receipt_id": "model_receipt_other"},
        {"hypothesis_id": "hypothesis_other"},
        {"domain": "different_domain"},
        {"reference_class": "A different reference class"},
        {"base_rate": 0.11},
        {"source_ids": ("source_lab_a", "source_lab_b")},
        {"evidence_quality": 0.41},
        {"outcome_kind": "continuous", "scoring_rule": "absolute_error"},
        {
            "forecast_id": "forecast_changed_identity",
            "root_forecast_id": "forecast_changed_identity",
        },
        {
            "forecast_id": "forecast_changed_revision",
            "root_forecast_id": "forecast_intervention_v1",
            "previous_revision_id": "forecast_intervention_v1",
        },
    ],
)
def test_forecast_receipt_hash_binds_canonical_contract_payload(
    updates: dict[str, object],
) -> None:
    original = _entry()
    assert original.contract_receipt is not None

    with pytest.raises(ValueError, match="contract receipt"):
        _entry(contract_receipt=original.contract_receipt, **updates)


def test_arbitrary_well_formed_forecast_hash_is_not_verification() -> None:
    with pytest.raises(ValueError, match="payload hash"):
        _entry(contract_receipt=_contract_receipt(contract_sha256="a" * 64))


@pytest.mark.parametrize(
    "changes",
    [
        {"previous_revision_id": "forecast_different_target"},
        {"forecast_id": "forecast_different_replacement"},
        {"probability": 0.22},
    ],
)
def test_supersession_receipt_binds_chain_target_and_replacement(
    changes: dict[str, object],
) -> None:
    original = _entry()
    replacement = _entry(
        forecast_id="forecast_intervention_v2",
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.forecast_id,
        created_at=NOW + dt.timedelta(days=1),
        horizon=NOW + dt.timedelta(days=45),
        contract_receipt_id="contract_forecast_2",
    )
    assert replacement.supersession_receipt is not None

    request: dict[str, object] = {
        "forecast_id": replacement.forecast_id,
        "root_forecast_id": original.root_forecast_id,
        "previous_revision_id": original.forecast_id,
        "created_at": replacement.created_at,
        "horizon": replacement.horizon,
        "contract_receipt_id": replacement.contract_receipt_id,
        "supersession_receipt": replacement.supersession_receipt,
    }
    request.update(changes)
    with pytest.raises(ValueError, match="supersession receipt payload hash"):
        _entry(**request)


def test_supersession_and_resolution_require_typed_operation_receipts() -> None:
    original = _entry()
    with pytest.raises(ValueError, match="validated supersession receipt"):
        _entry(
            forecast_id="forecast_missing_supersession_receipt",
            root_forecast_id=original.root_forecast_id,
            previous_revision_id=original.forecast_id,
            created_at=NOW + dt.timedelta(days=1),
            horizon=NOW + dt.timedelta(days=45),
            contract_receipt_id="contract_missing_supersession_receipt",
            supersession_receipt=None,
        )

    ledger = InMemoryForecastLedger()
    ledger.append(original)
    with pytest.raises(TypeError, match="typed operation receipt"):
        ledger.resolve(
            original.forecast_id,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_resolution",),
            source_ids=("source_resolution",),
            resolved_at=NOW + dt.timedelta(days=10),
            review_receipt_id="review_missing_operation_receipt",
            operation_receipt=None,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"resolution_evidence_ids": ("ev_different_resolution",)},
        {"source_ids": ("source_different_resolution",)},
        {"status": "disconfirmed", "outcome": False},
        {"resolved_at": NOW + dt.timedelta(days=11)},
    ],
)
def test_resolution_receipt_binds_target_outcome_evidence_and_time(
    changes: dict[str, object],
) -> None:
    entry = _entry()
    ledger = InMemoryForecastLedger()
    ledger.append(entry)
    resolved_at = NOW + dt.timedelta(days=10)
    receipt = _operation_receipt(
        "resolve",
        _resolution_payload(
            entry,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_resolution",),
            source_ids=("source_resolution",),
            resolved_at=resolved_at,
        ),
        receipt_id="review_bound_resolution",
        issued_at=resolved_at,
    )

    request: dict[str, object] = {
        "status": "confirmed",
        "outcome": True,
        "resolution_evidence_ids": ("ev_resolution",),
        "source_ids": ("source_resolution",),
        "resolved_at": resolved_at,
        "review_receipt_id": "review_bound_resolution",
        "operation_receipt": receipt,
    }
    request.update(changes)
    with pytest.raises(ValueError, match="resolution receipt payload hash"):
        ledger.resolve(
            entry.forecast_id,
            **request,  # type: ignore[arg-type]
        )


def test_resolution_preserves_original_and_records_binary_brier_score() -> None:
    original = _entry()
    ledger = InMemoryForecastLedger()
    ledger.append(original)

    resolution = _resolve(
        ledger,
        original,
        status="confirmed",
        outcome=True,
        resolution_evidence_ids=("ev_resolution_release_a", "ev_resolution_release_b"),
        source_ids=("source_release_a", "source_release_b"),
        resolved_at=NOW + dt.timedelta(days=20),
        review_receipt_id="review_resolution_1",
    )

    assert resolution.brier_score == 0.09
    assert resolution.calibration_bucket == "0.7-0.8"
    assert ledger.get_forecast(original.forecast_id) == original
    assert ledger.status_of(original.forecast_id) == "confirmed"
    history = ledger.history(original.root_forecast_id)
    assert history.entries == (original,)
    assert history.resolutions == (resolution,)


def test_unknown_outcome_is_expired_unresolved_and_not_scored_false() -> None:
    ledger = InMemoryForecastLedger()
    entry = _entry()
    ledger.append(entry)

    resolution = _resolve(
        ledger,
        entry,
        status="expired_unresolved",
        outcome=None,
        resolution_evidence_ids=("ev_resolution_gap",),
        source_ids=("source_resolution_review",),
        resolved_at=entry.horizon + dt.timedelta(days=1),
        review_receipt_id="review_resolution_gap",
    )

    assert resolution.brier_score is None
    assert ledger.calibration() == ()


def test_expired_unresolved_requires_deadline_to_have_passed() -> None:
    ledger = InMemoryForecastLedger()
    entry = _entry()
    ledger.append(entry)

    with pytest.raises(ValueError, match="horizon"):
        _resolve(
            ledger,
            entry,
            status="expired_unresolved",
            outcome=None,
            resolution_evidence_ids=("ev_early_review",),
            source_ids=("source_early_review",),
            resolved_at=entry.horizon - dt.timedelta(seconds=1),
            review_receipt_id="review_too_early",
        )


def test_supersession_keeps_old_revision_queryable_and_derives_status() -> None:
    original = _entry()
    replacement = _entry(
        forecast_id="forecast_intervention_v2",
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.forecast_id,
        probability=0.58,
        statement=(
            "By 2026-08-25, at least two independent simulator projects will publish "
            "an intervention-consistency metric."
        ),
        horizon=NOW + dt.timedelta(days=45),
        contract_receipt_id="contract_forecast_2",
        created_at=NOW + dt.timedelta(days=1),
    )
    ledger = InMemoryForecastLedger()
    ledger.append(original)

    persisted = ledger.supersede(original.forecast_id, replacement)

    assert persisted == replacement
    assert ledger.get_forecast(original.forecast_id) == original
    assert ledger.get_forecast(replacement.forecast_id) == replacement
    assert ledger.status_of(original.forecast_id) == "superseded"
    assert ledger.status_of(replacement.forecast_id) == "pending"
    assert ledger.latest(original.root_forecast_id) == replacement


def test_superseded_forecast_rejects_resolution_and_imported_score() -> None:
    original = _entry()
    resolved_ledger = InMemoryForecastLedger()
    resolved_ledger.append(original)
    stale_resolution = _resolve(
        resolved_ledger,
        original,
        status="confirmed",
        outcome=True,
        resolution_evidence_ids=("ev_stale_resolution",),
        source_ids=("source_stale_resolution",),
        resolved_at=NOW + dt.timedelta(days=10),
        review_receipt_id="review_stale_resolution",
    )
    replacement = _entry(
        forecast_id="forecast_intervention_v2",
        root_forecast_id=original.root_forecast_id,
        previous_revision_id=original.forecast_id,
        probability=0.58,
        created_at=NOW + dt.timedelta(days=1),
        horizon=NOW + dt.timedelta(days=45),
        contract_receipt_id="contract_forecast_2",
    )
    ledger = InMemoryForecastLedger()
    ledger.append(original)
    ledger.supersede(original.forecast_id, replacement)

    with pytest.raises(ValueError, match="superseded"):
        _resolve(
            ledger,
            original,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_late_resolution",),
            source_ids=("source_late_resolution",),
            resolved_at=NOW + dt.timedelta(days=10),
            review_receipt_id="review_late_resolution",
        )
    with pytest.raises(ValueError, match="superseded"):
        ledger._import_resolution(stale_resolution)
    assert ledger.calibration() == ()


def test_identical_resolution_is_idempotent_but_conflict_is_rejected() -> None:
    ledger = InMemoryForecastLedger()
    entry = _entry()
    ledger.append(entry)
    kwargs = {
        "status": "confirmed",
        "outcome": True,
        "resolution_evidence_ids": ("ev_resolution",),
        "source_ids": ("source_resolution",),
        "resolved_at": NOW + dt.timedelta(days=10),
        "review_receipt_id": "review_idempotent",
    }

    first = _resolve(ledger, entry, **kwargs)
    repeated = _resolve(ledger, entry, **kwargs)

    assert repeated is first
    assert len(ledger.history(entry.root_forecast_id).resolutions) == 1
    with pytest.raises(ValueError, match="conflicting resolution"):
        _resolve(
            ledger,
            entry,
            status="disconfirmed",
            outcome=False,
            resolution_evidence_ids=("ev_resolution",),
            source_ids=("source_resolution",),
            resolved_at=NOW + dt.timedelta(days=11),
            review_receipt_id="review_idempotent",
        )


def test_nonbinary_forecast_requires_explicit_nonbinary_scoring_rule() -> None:
    with pytest.raises(ValueError, match="explicit scoring rule"):
        _entry(outcome_kind="continuous", scoring_rule="brier")

    forecast = _entry(outcome_kind="continuous", scoring_rule="absolute_error")
    ledger = InMemoryForecastLedger()
    ledger.append(forecast)
    resolution = _resolve(
        ledger,
        forecast,
        status="confirmed",
        outcome=0.82,
        score=0.12,
        resolution_evidence_ids=("ev_measurement",),
        source_ids=("source_measurement",),
        resolved_at=NOW + dt.timedelta(days=20),
        review_receipt_id="review_continuous",
    )

    assert resolution.brier_score is None
    assert resolution.score == 0.12
    assert ledger.calibration() == ()


def test_legacy_unvalidated_is_queryable_but_excluded_from_calibration() -> None:
    ledger = InMemoryForecastLedger()
    legacy = LegacyForecast(
        forecast_id="forecast_legacy_062",
        dossier_id="dossier_frontier",
        statement="Track future adoption.",
        probability=0.62,
        horizon="30-90 days",
        hypothesis_id=None,
        evidence_ids=(),
        created_at="2026-07-10T00:00:00+00:00",
        validation_reasons=("missing_evidence", "missing_hypothesis_linkage"),
        raw={"source": "research_institute_loop"},
    )
    ledger.import_legacy(legacy)
    entry = _entry()
    ledger.append(entry)
    _resolve(
        ledger,
        entry,
        status="confirmed",
        outcome=True,
        resolution_evidence_ids=("ev_resolution",),
        source_ids=("source_resolution",),
        resolved_at=NOW + dt.timedelta(days=20),
        review_receipt_id="review_calibration",
    )

    assert ledger.get_forecast(legacy.forecast_id).status == "legacy_unvalidated"
    aggregates = ledger.calibration()
    assert len(aggregates) == 1
    assert aggregates[0].count == 1
    assert aggregates[0].mean_brier_score == 0.09
    assert aggregates[0].domain == "ai_systems"
    assert aggregates[0].horizon_bucket == "0-30d"
    assert aggregates[0].evidence_quality_bucket == "high"


def test_legacy_forecast_can_be_superseded_by_valid_typed_entry() -> None:
    ledger = InMemoryForecastLedger()
    legacy = LegacyForecast(
        forecast_id="forecast_legacy_root",
        dossier_id="dossier_frontier",
        statement="Track future adoption.",
        probability=0.62,
        horizon="30-90 days",
        hypothesis_id=None,
        evidence_ids=(),
        created_at="2026-07-10T00:00:00+00:00",
        validation_reasons=("missing_evidence", "missing_hypothesis_linkage"),
        raw={"source": "research_institute_loop"},
    )
    replacement = _entry(
        forecast_id="forecast_legacy_replacement",
        root_forecast_id=legacy.forecast_id,
        previous_revision_id=legacy.forecast_id,
    )
    ledger.import_legacy(legacy)

    ledger.supersede(legacy.forecast_id, replacement)

    assert ledger.status_of(legacy.forecast_id) == "superseded"
    assert ledger.latest(legacy.forecast_id) == replacement
    assert ledger.history(legacy.forecast_id).entries == (legacy, replacement)
    assert ledger.validated_forecasts() == (replacement,)


def test_legacy_timestamps_normalize_to_utc_and_malformed_values_are_explicit() -> None:
    valid = LegacyForecast(
        forecast_id="forecast_legacy_time",
        dossier_id="dossier_frontier",
        statement="Track future adoption.",
        probability=0.62,
        horizon="30-90 days",
        hypothesis_id=None,
        evidence_ids=(),
        created_at="2026-07-11T13:00:00+02:00",
        validation_reasons=("missing_evidence",),
        raw={},
    )
    malformed = LegacyForecast(
        forecast_id="forecast_legacy_bad_time",
        dossier_id="dossier_frontier",
        statement="Track future adoption.",
        probability=0.62,
        horizon="30-90 days",
        hypothesis_id=None,
        evidence_ids=(),
        created_at="not-a-timestamp",
        validation_reasons=("missing_evidence",),
        raw={},
    )

    assert valid.created_at == dt.datetime(2026, 7, 11, 11, 0, tzinfo=UTC)
    assert valid.created_at_status == "valid"
    assert malformed.created_at is None
    assert malformed.created_at_status == "malformed"
    assert "malformed_created_at" in malformed.validation_reasons


def test_history_uses_revision_links_not_lexical_legacy_timestamp_order() -> None:
    legacy = LegacyForecast(
        forecast_id="forecast_legacy_order_root",
        dossier_id="dossier_frontier",
        statement="Track future adoption.",
        probability=0.62,
        horizon="30-90 days",
        hypothesis_id=None,
        evidence_ids=(),
        created_at="2026-07-11T13:00:00+02:00",
        validation_reasons=("missing_evidence",),
        raw={},
    )
    replacement = _entry(
        forecast_id="forecast_after_legacy_time",
        root_forecast_id=legacy.forecast_id,
        previous_revision_id=legacy.forecast_id,
        created_at=NOW,
    )
    ledger = InMemoryForecastLedger()
    ledger.import_legacy(legacy)
    ledger.supersede(legacy.forecast_id, replacement)

    assert ledger.history(legacy.forecast_id).entries == (legacy, replacement)
    assert ledger.latest(legacy.forecast_id) == replacement


def _seed_dossier(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES ('dossier_frontier', 'frontier', 'Frontier', 'Track the frontier.',
                'active', 'developing', 'p0', 'private', 'topic_frontier', 1,
                '2026-07-10T00:00:00+00:00', '2026-07-10T00:00:00+00:00', '{}')
        """
    )
    connection.execute(
        """
        INSERT INTO dossier_hypotheses
          (id, dossier_id, question_id, title, statement, status, confidence,
           falsification_criteria, evidence_ids_json, version, created_at, updated_at,
           raw_json)
        VALUES ('hypothesis_intervention', 'dossier_frontier', NULL, 'Intervention metrics',
                'Intervention metrics will spread.', 'active', 0.7,
                'No adoption by the deadline.', '["ev_lab_a"]', 1,
                '2026-07-10T00:00:00+00:00', '2026-07-10T00:00:00+00:00', '{}')
        """
    )
    connection.commit()


class _RacingSQLiteRepository(SQLiteDossierRepository):
    """Forces old read-then-insert adapters to reach INSERT concurrently."""

    def __init__(self, connection: sqlite3.Connection, insert_barrier: threading.Barrier) -> None:
        super().__init__(connection)
        self.insert_barrier = insert_barrier

    def add_forecast(self, forecast: DossierForecast) -> DossierForecast:
        self.insert_barrier.wait(timeout=10)
        return super().add_forecast(forecast)


def _initialize_file_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
    finally:
        connection.close()


def test_dossier_forecasts_adapter_appends_typed_records_without_schema_mutation() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
        repository = SQLiteDossierRepository(connection)
        repository.add_forecast(
            DossierForecast(
                id="forecast_legacy_062",
                dossier_id="dossier_frontier",
                hypothesis_id="hypothesis_intervention",
                title="Generic forecast",
                forecast_text="Track future adoption.",
                horizon="30-90 days",
                status="watching",
                confidence=0.62,
                trigger_conditions=("new paper/code appears",),
                disconfirming_conditions=(),
                evidence_ids=("ev_lab_a",),
                version=1,
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T00:00:00+00:00",
                raw={"source": "research_institute_loop"},
            )
        )
        adapter = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")

        assert isinstance(adapter.get_forecast("forecast_legacy_062"), LegacyForecast)
        assert adapter.validated_forecasts() == ()

        entry = _entry()
        adapter.append(entry)
        resolution = _resolve(
            adapter,
            entry,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_resolution_a", "ev_resolution_b"),
            source_ids=("source_resolution_a", "source_resolution_b"),
            resolved_at=NOW + dt.timedelta(days=20),
            review_receipt_id="review_adapter",
        )

        rows = connection.execute(
            "SELECT id, raw_json FROM dossier_forecasts ORDER BY created_at, id"
        ).fetchall()
        assert len(rows) == 3
        assert {row[0] for row in rows} == {
            "forecast_legacy_062",
            entry.forecast_id,
            resolution.resolution_id,
        }
        assert adapter.get_forecast(entry.forecast_id) == entry
        assert adapter.calibration()[0].mean_brier_score == 0.09
        persisted_calibration = connection.execute(
            """
            SELECT domain, horizon_bucket, confidence_bucket,
                   evidence_quality_bucket, resolved_count, mean_brier_score
            FROM foresight_calibration_aggregates
            WHERE dossier_id='dossier_frontier'
            """
        ).fetchall()
        assert persisted_calibration == [
            ("ai_systems", "0-30d", "0.7-0.8", "high", 1, 0.09)
        ]

        reloaded = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")
        assert reloaded.history(entry.root_forecast_id).resolutions == (resolution,)
        assert reloaded.get_forecast("forecast_legacy_062").status == "legacy_unvalidated"
    finally:
        connection.close()


def test_dossier_adapter_verifies_idempotent_persisted_row_equality() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
        adapter = DossierForecastLedgerAdapter(
            SQLiteDossierRepository(connection),
            dossier_id="dossier_frontier",
        )
        entry = _entry()

        assert adapter.append(entry) == entry
        assert adapter.append(entry) == entry
        assert connection.execute("SELECT COUNT(*) FROM dossier_forecasts").fetchone()[0] == 1

        connection.execute(
            "UPDATE dossier_forecasts SET confidence = 0.11 WHERE id = ?",
            (entry.forecast_id,),
        )
        connection.commit()

        with pytest.raises(ForecastPersistenceConflict, match="persisted row"):
            adapter.append(entry)
    finally:
        connection.close()


def test_supersession_replay_uses_immutable_target_version_after_later_revision() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
        adapter = DossierForecastLedgerAdapter(
            SQLiteDossierRepository(connection),
            dossier_id="dossier_frontier",
        )
        first = _entry()
        second = _entry(
            forecast_id="forecast_intervention_v2",
            root_forecast_id=first.root_forecast_id,
            previous_revision_id=first.forecast_id,
            created_at=NOW + dt.timedelta(days=1),
            horizon=NOW + dt.timedelta(days=45),
            contract_receipt_id="contract_forecast_2",
        )
        third = _entry(
            forecast_id="forecast_intervention_v3",
            root_forecast_id=first.root_forecast_id,
            previous_revision_id=second.forecast_id,
            created_at=NOW + dt.timedelta(days=2),
            horizon=NOW + dt.timedelta(days=60),
            contract_receipt_id="contract_forecast_3",
        )
        adapter.append(first)
        adapter.supersede(first.forecast_id, second)
        adapter.supersede(second.forecast_id, third)

        assert adapter.supersede(first.forecast_id, second) == second

        versions = dict(
            connection.execute(
                "SELECT id, version FROM dossier_forecasts WHERE status = 'pending'"
            ).fetchall()
        )
        assert versions == {
            first.forecast_id: 1,
            second.forecast_id: 2,
            third.forecast_id: 3,
        }
    finally:
        connection.close()


def test_concurrent_append_has_one_persisted_winner(tmp_path: Path) -> None:
    database = tmp_path / "append-race.sqlite"
    _initialize_file_database(database)
    start = threading.Barrier(2)
    old_insert = threading.Barrier(2)
    entries = (_entry(probability=0.7), _entry(probability=0.31))

    def worker(entry: ForecastEntry) -> tuple[str, object]:
        connection = sqlite3.connect(database, timeout=10)
        try:
            adapter = DossierForecastLedgerAdapter(
                _RacingSQLiteRepository(connection, old_insert),
                dossier_id="dossier_frontier",
            )
            start.wait(timeout=10)
            try:
                return ("ok", adapter.append(entry).probability)
            except Exception as exc:  # noqa: BLE001 - the result class is asserted below
                return ("error", type(exc).__name__)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, entries))

    assert [status for status, _value in results].count("ok") == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM dossier_forecasts").fetchone()[0] == 1
        persisted_probability = connection.execute(
            "SELECT confidence FROM dossier_forecasts"
        ).fetchone()[0]
    assert persisted_probability == next(value for status, value in results if status == "ok")


def test_concurrent_supersession_cannot_branch_revision_history(tmp_path: Path) -> None:
    database = tmp_path / "supersede-race.sqlite"
    _initialize_file_database(database)
    with sqlite3.connect(database) as connection:
        DossierForecastLedgerAdapter(
            SQLiteDossierRepository(connection),
            dossier_id="dossier_frontier",
        ).append(_entry())
    start = threading.Barrier(2)
    old_insert = threading.Barrier(2)
    replacements = (
        _entry(
            forecast_id="forecast_branch_a",
            root_forecast_id="forecast_intervention_v1",
            previous_revision_id="forecast_intervention_v1",
            created_at=NOW + dt.timedelta(minutes=1),
            horizon=NOW + dt.timedelta(days=31),
        ),
        _entry(
            forecast_id="forecast_branch_b",
            root_forecast_id="forecast_intervention_v1",
            previous_revision_id="forecast_intervention_v1",
            created_at=NOW + dt.timedelta(minutes=2),
            horizon=NOW + dt.timedelta(days=32),
        ),
    )

    def worker(replacement: ForecastEntry) -> tuple[str, str]:
        connection = sqlite3.connect(database, timeout=10)
        try:
            adapter = DossierForecastLedgerAdapter(
                _RacingSQLiteRepository(connection, old_insert),
                dossier_id="dossier_frontier",
            )
            start.wait(timeout=10)
            try:
                return (
                    "ok",
                    adapter.supersede("forecast_intervention_v1", replacement).forecast_id,
                )
            except Exception as exc:  # noqa: BLE001 - the result class is asserted below
                return ("error", type(exc).__name__)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, replacements))

    assert [status for status, _value in results].count("ok") == 1
    with sqlite3.connect(database) as connection:
        raw_rows = connection.execute("SELECT raw_json FROM dossier_forecasts").fetchall()
    previous_links = [json.loads(row[0]).get("previous_revision_id") for row in raw_rows]
    assert previous_links.count("forecast_intervention_v1") == 1


def test_concurrent_resolution_has_one_terminal_outcome(tmp_path: Path) -> None:
    database = tmp_path / "resolution-race.sqlite"
    _initialize_file_database(database)
    with sqlite3.connect(database) as connection:
        DossierForecastLedgerAdapter(
            SQLiteDossierRepository(connection),
            dossier_id="dossier_frontier",
        ).append(_entry())
    start = threading.Barrier(2)
    old_insert = threading.Barrier(2)
    outcomes = (("confirmed", True), ("disconfirmed", False))

    def worker(item: tuple[str, bool]) -> tuple[str, str]:
        status, outcome = item
        connection = sqlite3.connect(database, timeout=10)
        try:
            adapter = DossierForecastLedgerAdapter(
                _RacingSQLiteRepository(connection, old_insert),
                dossier_id="dossier_frontier",
            )
            start.wait(timeout=10)
            try:
                entry = _entry()
                resolution = _resolve(
                    adapter,
                    entry,
                    status=status,
                    outcome=outcome,
                    resolution_evidence_ids=(f"ev_{status}",),
                    source_ids=(f"source_{status}",),
                    resolved_at=NOW + dt.timedelta(days=10),
                    review_receipt_id=f"review_{status}",
                )
                return ("ok", resolution.status)
            except Exception as exc:  # noqa: BLE001 - the result class is asserted below
                return ("error", type(exc).__name__)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, outcomes))

    assert [status for status, _value in results].count("ok") == 1
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT status FROM dossier_forecasts WHERE status != 'pending'"
        ).fetchall()
    assert len(rows) == 1


def test_dossier_adapter_persists_legacy_supersession_as_a_new_row() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
        repository = SQLiteDossierRepository(connection)
        repository.add_forecast(
            DossierForecast(
                id="forecast_legacy_root",
                dossier_id="dossier_frontier",
                hypothesis_id=None,
                title="Generic forecast",
                forecast_text="Track future adoption.",
                horizon="30-90 days",
                status="watching",
                confidence=0.62,
                trigger_conditions=("new paper/code appears",),
                disconfirming_conditions=(),
                evidence_ids=(),
                version=1,
                created_at="2026-07-10T00:00:00+00:00",
                updated_at="2026-07-10T00:00:00+00:00",
                raw={"source": "research_institute_loop"},
            )
        )
        adapter = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")
        replacement = _entry(
            forecast_id="forecast_legacy_replacement",
            root_forecast_id="forecast_legacy_root",
            previous_revision_id="forecast_legacy_root",
        )

        adapter.supersede("forecast_legacy_root", replacement)

        assert connection.execute("SELECT COUNT(*) FROM dossier_forecasts").fetchone()[0] == 2
        reloaded = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")
        assert reloaded.status_of("forecast_legacy_root") == "superseded"
        assert reloaded.latest("forecast_legacy_root") == replacement
        assert reloaded.validated_forecasts() == (replacement,)
    finally:
        connection.close()


def test_tampered_persisted_brier_is_legacy_unvalidated_not_calibration() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        _seed_dossier(connection)
        repository = SQLiteDossierRepository(connection)
        adapter = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")
        entry = _entry()
        adapter.append(entry)
        resolution = _resolve(
            adapter,
            entry,
            status="confirmed",
            outcome=True,
            resolution_evidence_ids=("ev_resolution",),
            source_ids=("source_resolution",),
            resolved_at=NOW + dt.timedelta(days=20),
            review_receipt_id="review_tamper",
        )
        raw = json.loads(
            connection.execute(
                "SELECT raw_json FROM dossier_forecasts WHERE id = ?",
                (resolution.resolution_id,),
            ).fetchone()[0]
        )
        raw["resolution"]["brier_score"] = 0.0
        raw["resolution"]["score"] = 0.0
        connection.execute(
            "UPDATE dossier_forecasts SET raw_json = ? WHERE id = ?",
            (json.dumps(raw), resolution.resolution_id),
        )
        connection.commit()

        reloaded = DossierForecastLedgerAdapter(repository, dossier_id="dossier_frontier")

        assert reloaded.calibration() == ()
        assert isinstance(reloaded.get_forecast(resolution.resolution_id), LegacyForecast)
        assert "malformed_typed_payload" in reloaded.get_forecast(
            resolution.resolution_id
        ).validation_reasons
    finally:
        connection.close()


def test_full_foresight_fixture_produces_reproducible_metric_receipt() -> None:
    observations = (
        TrajectoryObservation(
            dossier_id="dossier_frontier",
            evidence_id="ev_lab_a",
            source_id="source_lab_a",
            independence_group="origin_a",
            observed_at=NOW - dt.timedelta(days=20),
            signal_kind="metric_adoption",
            value=1,
            provenance_kind="official_release",
        ),
        TrajectoryObservation(
            dossier_id="dossier_frontier",
            evidence_id="ev_lab_b",
            source_id="source_lab_b",
            independence_group="origin_b",
            observed_at=NOW - dt.timedelta(days=10),
            signal_kind="metric_adoption",
            value=2,
            provenance_kind="primary_research",
        ),
        TrajectoryObservation(
            dossier_id="dossier_frontier",
            evidence_id="ev_lab_c",
            source_id="source_lab_c",
            independence_group="origin_c",
            observed_at=NOW - dt.timedelta(days=1),
            signal_kind="metric_adoption",
            value=3,
            provenance_kind="code_release",
        ),
    )
    trajectory = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=CoverageReceipt(
            receipt_id="coverage_fixture",
            window_days=30,
            window_start=NOW - dt.timedelta(days=30),
            window_end=NOW,
            expected_source_groups=("origin_a", "origin_b", "origin_c"),
            observed_source_groups=("origin_a", "origin_b", "origin_c"),
            missing_intervals=(),
            collection_status="complete",
        ),
        window_days=30,
        as_of=NOW,
    )
    opportunity = OpportunityVector(
        opportunity_id="opp_fixture",
        dossier_id=trajectory.dossier_id,
        opportunity_type="research",
        why_now="The measured trajectory is accelerating across independent projects.",
        enabling_changes=("Three public implementations",),
        prerequisites=("Reproduce one metric",),
        competition=0.2,
        expected_value=0.8,
        cost=0.1,
        reversibility=0.9,
        user_fit=0.8,
        uncertainty=trajectory.uncertainty,
        evidence_ids=trajectory.evidence_ids,
        source_ids=trajectory.source_ids,
        expires_at=NOW + dt.timedelta(days=30),
        novelty=0.8,
        independent_convergence=0.9,
        enabling_change_strength=0.8,
        expected_information_gain=0.85,
        tractability=0.9,
        public_confidence=0.7,
        falsifiers=("No fourth independent implementation appears.",),
        causal_hypothesis=CausalHypothesis(
            catalyst="Independent public implementations appeared.",
            mechanism="Reusable metrics lower adoption cost.",
            alternative_explanations=("One benchmark synchronized release timing.",),
            counterfactual="Without reusable metrics, adoption would remain flat.",
            observable_discriminators=("A fourth independent project adopts the metric.",),
            reversal_evidence=("Existing projects remove the metric after evaluation.",),
        ),
    )
    entry = _entry(
        evidence_ids=opportunity.evidence_ids,
        source_ids=opportunity.source_ids,
        probability=opportunity.public_confidence,
    )
    ledger = InMemoryForecastLedger()
    ledger.append(entry)
    action = compile_action(
        opportunity,
        action_type="research",
        objective="Find and archive the fourth independent implementation.",
        budget=ActionBudget(max_minutes=60, max_cost_usd=0, max_external_calls=4),
        success_criteria=("Archive one new independent implementation.",),
        failure_criteria=("Four bounded queries yield no independent implementation.",),
        details={
            "missing_evidence": ["fourth independent implementation"],
            "query_plan": ["Search official repositories."],
            "stop_condition": "Stop at one new group or four queries.",
        },
        access_class=ActionAccessClass.PUBLIC_OPEN,
        now=NOW,
    )
    resolution = _resolve(
        ledger,
        entry,
        status="confirmed",
        outcome=True,
        resolution_evidence_ids=("ev_fourth_lab",),
        source_ids=("source_fourth_lab",),
        resolved_at=NOW + dt.timedelta(days=14),
        review_receipt_id="review_e2e_fixture",
    )

    metric = ledger.calibration()[0]
    assert trajectory.direction == "accelerating"
    assert action.status == "queued"
    assert resolution.brier_score == 0.09
    assert metric.count == 1
    assert metric.mean_brier_score == 0.09
