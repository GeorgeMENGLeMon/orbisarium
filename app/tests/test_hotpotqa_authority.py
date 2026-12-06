from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import getinfo.experiments.hotpotqa_authority as hotpotqa_authority_module
from getinfo.experiments.hotpotqa_authority import (
    IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256,
    HotpotQAAuthority,
    HotpotQAAuthorityBlocked,
    create_test_hotpotqa_authority,
    load_production_hotpotqa_authority,
)


REQUEST_ID = "hotpotqa-live-request-1"
REQUEST_SHA256 = "1" * 64
JOB_SHA256 = "2" * 64
ISOLATION_SHA256 = IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256


def _claim(authority, bundle_root: Path, phase: str = "prediction_without_gold"):
    return authority.claim_phase(
        request_id=REQUEST_ID,
        request_sha256=REQUEST_SHA256,
        job_bundle_sha256=JOB_SHA256,
        phase=phase,
        bundle_root=bundle_root,
    )


def test_test_authority_is_never_production_trusted(tmp_path: Path) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")

    assert authority.trust_class == "implementation_only"
    with pytest.raises(HotpotQAAuthorityBlocked, match="not production trusted"):
        authority.require_production_trust()


def test_production_authority_loader_rejects_unprivileged_local_material(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "getinfo-home"
    key_path = home / "secrets" / "hotpotqa" / "authority.key"
    key_path.parent.mkdir(parents=True)
    key_path.write_bytes(b"x" * 32)
    key_path.chmod(0o600)
    monkeypatch.setattr(hotpotqa_authority_module.os, "geteuid", lambda: 501)

    with pytest.raises(
        HotpotQAAuthorityBlocked,
        match="root-owned production authority",
    ):
        load_production_hotpotqa_authority(home)


def test_completion_recovers_after_receipt_write_interruption(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")
    original_write_receipt = authority._write_receipt
    calls = 0

    def interrupt_once(*, stem, body):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("simulated receipt filesystem interruption")
        return original_write_receipt(stem=stem, body=body)

    monkeypatch.setattr(authority, "_write_receipt", interrupt_once)

    with pytest.raises(OSError, match="filesystem interruption"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=ISOLATION_SHA256,
        )

    assert authority.phase_state(REQUEST_ID, claim.phase) == "completing"
    recovered = authority.complete_phase(
        claim,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )

    assert authority.phase_state(REQUEST_ID, claim.phase) == "completed"
    assert authority.verify_receipt(recovered.receipt_path)["state"] == "completed"


def test_completion_recovery_rejects_changed_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")

    def interrupt(*, stem, body):
        raise OSError("simulated receipt filesystem interruption")

    monkeypatch.setattr(authority, "_write_receipt", interrupt)
    with pytest.raises(OSError, match="filesystem interruption"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=ISOLATION_SHA256,
        )

    with pytest.raises(HotpotQAAuthorityBlocked, match="does not match"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="a" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=ISOLATION_SHA256,
        )


def test_completion_recovery_rejects_changed_isolation_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")

    def interrupt(*, stem, body):
        raise OSError("simulated receipt filesystem interruption")

    monkeypatch.setattr(authority, "_write_receipt", interrupt)
    with pytest.raises(OSError, match="filesystem interruption"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=ISOLATION_SHA256,
        )

    with pytest.raises(HotpotQAAuthorityBlocked, match="does not match"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256="a" * 64,
        )


def test_failure_recovers_after_receipt_write_interruption(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")
    original_write_receipt = authority._write_receipt
    calls = 0

    def interrupt_once(*, stem, body):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("simulated failure receipt interruption")
        return original_write_receipt(stem=stem, body=body)

    monkeypatch.setattr(authority, "_write_receipt", interrupt_once)
    with pytest.raises(OSError, match="failure receipt interruption"):
        authority.fail_phase(
            claim,
            error_type="provider_timeout",
            detail_sha256="3" * 64,
        )

    assert authority.phase_state(REQUEST_ID, claim.phase) == "failing"
    recovered = authority.fail_phase(
        claim,
        error_type="provider_timeout",
        detail_sha256="3" * 64,
    )

    assert authority.phase_state(REQUEST_ID, claim.phase) == "failed"
    assert authority.verify_receipt(recovered.receipt_path)["state"] == "failed"


def test_import_recovers_after_receipt_write_interruption(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    prediction = _claim(authority, tmp_path / "bundle")
    prediction_receipt = authority.complete_phase(
        prediction,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    evaluation = _claim(
        authority,
        tmp_path / "bundle",
        phase="evaluation_without_model_provider",
    )
    evaluation_receipt = authority.complete_phase(
        evaluation,
        worker_receipt_sha256="7" * 64,
        result_artifact_sha256="8" * 64,
        provider_attestation_sha256=None,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    original_write_receipt = authority._write_receipt
    calls = 0

    def interrupt_once(*, stem, body):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("simulated import receipt interruption")
        return original_write_receipt(stem=stem, body=body)

    monkeypatch.setattr(authority, "_write_receipt", interrupt_once)
    arguments = {
        "request_id": REQUEST_ID,
        "request_sha256": REQUEST_SHA256,
        "prediction_receipt_sha256": prediction_receipt.receipt_sha256,
        "evaluation_receipt_sha256": evaluation_receipt.receipt_sha256,
        "imported_run_sha256": "9" * 64,
    }
    with pytest.raises(OSError, match="import receipt interruption"):
        authority.consume_import(**arguments)

    recovered = authority.consume_import(**arguments)
    assert authority.verify_receipt(recovered.receipt_path)["state"] == "imported"
    with pytest.raises(HotpotQAAuthorityBlocked, match="already consumed"):
        authority.consume_import(**arguments)


def test_global_registry_rejects_duplicate_claim_after_bundle_copy(
    tmp_path: Path,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    first = _claim(authority, tmp_path / "bundle-a")

    assert first.phase == "prediction_without_gold"
    with pytest.raises(HotpotQAAuthorityBlocked, match="already claimed"):
        _claim(authority, tmp_path / "bundle-copy")


def test_failed_phase_is_durable_and_requires_a_new_request_id(tmp_path: Path) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")
    failure = authority.fail_phase(
        claim,
        error_type="provider_timeout",
        detail_sha256="3" * 64,
    )

    assert authority.verify_receipt(failure.receipt_path)["state"] == "failed"
    assert authority.phase_state(REQUEST_ID, claim.phase) == "failed"
    with pytest.raises(HotpotQAAuthorityBlocked, match="already claimed"):
        _claim(authority, tmp_path / "bundle")


def test_completion_and_import_are_bound_and_single_use(tmp_path: Path) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    prediction = _claim(authority, tmp_path / "bundle")
    prediction_receipt = authority.complete_phase(
        prediction,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    evaluation = _claim(
        authority,
        tmp_path / "bundle",
        phase="evaluation_without_model_provider",
    )
    evaluation_receipt = authority.complete_phase(
        evaluation,
        worker_receipt_sha256="7" * 64,
        result_artifact_sha256="8" * 64,
        provider_attestation_sha256=None,
        isolation_policy_sha256=ISOLATION_SHA256,
    )

    prediction_payload = authority.verify_receipt(
        prediction_receipt.receipt_path
    )
    evaluation_payload = authority.verify_receipt(
        evaluation_receipt.receipt_path
    )
    assert prediction_payload["schema_version"] == 2
    assert prediction_payload["isolation_policy_sha256"] == ISOLATION_SHA256
    assert evaluation_payload["isolation_policy_sha256"] == ISOLATION_SHA256

    loaded_prediction = authority.completed_phase_receipt(
        request_id=REQUEST_ID,
        phase="prediction_without_gold",
    )
    loaded_evaluation = authority.completed_phase_receipt(
        request_id=REQUEST_ID,
        phase="evaluation_without_model_provider",
    )
    assert loaded_prediction.receipt_sha256 == prediction_receipt.receipt_sha256
    assert loaded_evaluation.receipt_sha256 == evaluation_receipt.receipt_sha256

    import_receipt = authority.consume_import(
        request_id=REQUEST_ID,
        request_sha256=REQUEST_SHA256,
        prediction_receipt_sha256=prediction_receipt.receipt_sha256,
        evaluation_receipt_sha256=evaluation_receipt.receipt_sha256,
        imported_run_sha256="9" * 64,
    )

    payload = authority.verify_receipt(import_receipt.receipt_path)
    assert payload["state"] == "imported"
    assert payload["trust_class"] == "implementation_only"
    with pytest.raises(HotpotQAAuthorityBlocked, match="already consumed"):
        authority.consume_import(
            request_id=REQUEST_ID,
            request_sha256=REQUEST_SHA256,
            prediction_receipt_sha256=prediction_receipt.receipt_sha256,
            evaluation_receipt_sha256=evaluation_receipt.receipt_sha256,
            imported_run_sha256="9" * 64,
        )


def test_completed_phase_receipt_rejects_unfinished_or_tampered_state(
    tmp_path: Path,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")

    with pytest.raises(HotpotQAAuthorityBlocked, match="not completed"):
        authority.completed_phase_receipt(
            request_id=REQUEST_ID,
            phase=claim.phase,
        )

    receipt = authority.complete_phase(
        claim,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    payload = json.loads(receipt.receipt_path.read_text(encoding="utf-8"))
    payload["result_artifact_sha256"] = "a" * 64
    receipt.receipt_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(HotpotQAAuthorityBlocked, match="signature is invalid"):
        authority.completed_phase_receipt(
            request_id=REQUEST_ID,
            phase=claim.phase,
        )


def test_completed_phase_receipt_rejects_isolation_receipt_tamper(
    tmp_path: Path,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")
    receipt = authority.complete_phase(
        claim,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    payload = json.loads(receipt.receipt_path.read_text(encoding="utf-8"))
    payload["isolation_policy_sha256"] = "a" * 64
    receipt.receipt_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(HotpotQAAuthorityBlocked, match="signature is invalid"):
        authority.completed_phase_receipt(
            request_id=REQUEST_ID,
            phase=claim.phase,
        )


def test_completed_phase_receipt_rejects_isolation_ledger_mismatch(
    tmp_path: Path,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    claim = _claim(authority, tmp_path / "bundle")
    authority.complete_phase(
        claim,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256="6" * 64,
        isolation_policy_sha256=ISOLATION_SHA256,
    )
    with sqlite3.connect(authority.ledger_path) as conn:
        conn.execute(
            """
            UPDATE hotpotqa_authority_phases
            SET isolation_policy_sha256 = ?
            WHERE request_id = ? AND phase = ?
            """,
            ("a" * 64, REQUEST_ID, claim.phase),
        )

    with pytest.raises(HotpotQAAuthorityBlocked, match="does not match"):
        authority.completed_phase_receipt(
            request_id=REQUEST_ID,
            phase=claim.phase,
        )


def test_phase_schema_migrates_existing_ledger_idempotently(tmp_path: Path) -> None:
    root = tmp_path / "authority"
    root.mkdir()
    ledger_path = root / "authority.sqlite"
    with sqlite3.connect(ledger_path) as conn:
        conn.execute(
            """
            CREATE TABLE hotpotqa_authority_phases (
              request_id TEXT NOT NULL,
              request_sha256 TEXT NOT NULL,
              job_bundle_sha256 TEXT NOT NULL,
              phase TEXT NOT NULL,
              bundle_root TEXT NOT NULL,
              claim_id TEXT NOT NULL UNIQUE,
              state TEXT NOT NULL,
              claimed_at TEXT NOT NULL,
              finished_at TEXT,
              worker_receipt_sha256 TEXT,
              result_artifact_sha256 TEXT,
              provider_attestation_sha256 TEXT,
              authority_receipt_sha256 TEXT,
              error_type TEXT,
              detail_sha256 TEXT,
              PRIMARY KEY (request_id, phase)
            )
            """
        )

    authority = HotpotQAAuthority(
        key=b"k" * 32,
        trust_class="implementation_only",
        ledger_path=ledger_path,
        receipt_root=root / "receipts",
    )
    authority._initialize_ledger()
    with sqlite3.connect(ledger_path) as conn:
        columns = [
            row[1]
            for row in conn.execute(
                "PRAGMA table_info(hotpotqa_authority_phases)"
            )
        ]

    assert columns.count("isolation_policy_sha256") == 1


@pytest.mark.parametrize(
    ("phase", "provider_attestation_sha256"),
    [
        ("prediction_without_gold", "6" * 64),
        ("evaluation_without_model_provider", None),
    ],
)
def test_production_completion_rejects_implementation_only_isolation_digest(
    tmp_path: Path,
    phase: str,
    provider_attestation_sha256: str | None,
) -> None:
    authority = HotpotQAAuthority(
        key=b"p" * 32,
        trust_class="production_root",
        ledger_path=tmp_path / "authority.sqlite",
        receipt_root=tmp_path / "receipts",
    )
    claim = _claim(authority, tmp_path / "bundle", phase=phase)

    with pytest.raises(HotpotQAAuthorityBlocked, match="implementation-only"):
        authority.complete_phase(
            claim,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256=provider_attestation_sha256,
            isolation_policy_sha256=ISOLATION_SHA256,
        )

    receipt = authority.complete_phase(
        claim,
        worker_receipt_sha256="4" * 64,
        result_artifact_sha256="5" * 64,
        provider_attestation_sha256=provider_attestation_sha256,
        isolation_policy_sha256="a" * 64,
    )
    assert authority.verify_receipt(receipt.receipt_path)[
        "isolation_policy_sha256"
    ] == "a" * 64


def test_completion_requires_valid_isolation_and_phase_provider_semantics(
    tmp_path: Path,
) -> None:
    authority = create_test_hotpotqa_authority(tmp_path / "authority")
    prediction = _claim(authority, tmp_path / "bundle")
    with pytest.raises(ValueError, match="isolation_policy_sha256"):
        authority.complete_phase(
            prediction,
            worker_receipt_sha256="4" * 64,
            result_artifact_sha256="5" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=None,
        )

    evaluation = _claim(
        authority,
        tmp_path / "bundle",
        phase="evaluation_without_model_provider",
    )
    with pytest.raises(ValueError, match="must not carry provider"):
        authority.complete_phase(
            evaluation,
            worker_receipt_sha256="7" * 64,
            result_artifact_sha256="8" * 64,
            provider_attestation_sha256="6" * 64,
            isolation_policy_sha256=ISOLATION_SHA256,
        )


def test_authority_receipt_cannot_be_verified_by_another_authority(
    tmp_path: Path,
) -> None:
    first = create_test_hotpotqa_authority(tmp_path / "authority-a")
    second = create_test_hotpotqa_authority(tmp_path / "authority-b")
    claim = _claim(first, tmp_path / "bundle")
    receipt = first.fail_phase(
        claim,
        error_type="intentional_test_failure",
        detail_sha256="a" * 64,
    )

    with pytest.raises(HotpotQAAuthorityBlocked, match="signature is invalid"):
        second.verify_receipt(receipt.receipt_path)

    raw = json.loads(receipt.receipt_path.read_text(encoding="utf-8"))
    assert raw["integrity"]["authority_id"] == first.authority_id
