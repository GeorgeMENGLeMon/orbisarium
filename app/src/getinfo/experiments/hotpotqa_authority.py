from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


_PHASES = frozenset(
    {
        "prediction_without_gold",
        "evaluation_without_model_provider",
    }
)
_SHA256_LENGTH = 64
_SAFE_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}\Z")
IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256 = hashlib.sha256(
    b"getinformation/hotpotqa/implementation-only-isolation-policy/v1"
).hexdigest()


class HotpotQAAuthorityBlocked(ValueError):
    """The durable HotpotQA execution authority rejected an unsafe transition."""


@dataclass(frozen=True, slots=True)
class HotpotQAPhaseClaim:
    request_id: str
    request_sha256: str
    job_bundle_sha256: str
    phase: str
    bundle_root: str
    claim_id: str
    claimed_at: str


@dataclass(frozen=True, slots=True)
class HotpotQAAuthorityReceipt:
    receipt_path: Path
    receipt_sha256: str


def _required(value: object, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _sha256(value: object, name: str) -> str:
    normalized = _required(value, name).lower()
    if len(normalized) != _SHA256_LENGTH:
        raise ValueError(f"{name} must be a SHA-256 digest")
    try:
        int(normalized, 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a SHA-256 digest") from exc
    return normalized


def _safe_component(value: object, name: str) -> str:
    normalized = _required(value, name)
    if _SAFE_COMPONENT.fullmatch(normalized) is None:
        raise ValueError(f"{name} must be a safe identifier")
    return normalized


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class HotpotQAAuthority:
    """Narrow signing authority plus a host-global exactly-once ledger.

    The class never exposes a generic signing operation. Receipts are emitted
    only while performing validated phase/import state transitions.
    """

    def __init__(
        self,
        *,
        key: bytes,
        trust_class: str,
        ledger_path: Path,
        receipt_root: Path,
    ) -> None:
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("HotpotQA authority key must contain at least 32 bytes")
        if trust_class not in {"production_root", "implementation_only"}:
            raise ValueError("HotpotQA authority trust_class is invalid")
        self._key = key
        self.trust_class = trust_class
        self.authority_id = (
            "hotpotqa-authority-"
            + trust_class
            + "-"
            + hashlib.sha256(key).hexdigest()[:24]
        )
        self.ledger_path = Path(ledger_path).resolve()
        self.receipt_root = Path(receipt_root).resolve()
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.receipt_root.mkdir(parents=True, exist_ok=True)
        self._initialize_ledger()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.ledger_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _initialize_ledger(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hotpotqa_authority_phases (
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
                  isolation_policy_sha256 TEXT,
                  authority_receipt_sha256 TEXT,
                  error_type TEXT,
                  detail_sha256 TEXT,
                  PRIMARY KEY (request_id, phase)
                );
                CREATE TABLE IF NOT EXISTS hotpotqa_authority_imports (
                  request_id TEXT PRIMARY KEY,
                  request_sha256 TEXT NOT NULL,
                  prediction_receipt_sha256 TEXT NOT NULL,
                  evaluation_receipt_sha256 TEXT NOT NULL,
                  imported_run_sha256 TEXT NOT NULL,
                  state TEXT NOT NULL,
                  consumed_at TEXT NOT NULL,
                  authority_receipt_sha256 TEXT
                );
                """
            )
            phase_columns = {
                str(row[1])
                for row in conn.execute(
                    "PRAGMA table_info(hotpotqa_authority_phases)"
                )
            }
            if "isolation_policy_sha256" not in phase_columns:
                conn.execute(
                    """
                    ALTER TABLE hotpotqa_authority_phases
                    ADD COLUMN isolation_policy_sha256 TEXT
                    """
                )
        os.chmod(self.ledger_path, 0o600)

    def require_production_trust(self) -> None:
        if self.trust_class != "production_root":
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority is not production trusted"
            )

    def _signature(self, body: dict[str, Any]) -> str:
        return hmac.new(
            self._key,
            _canonical_bytes(body),
            hashlib.sha256,
        ).hexdigest()

    def _isolation_policy_sha256(self, value: object) -> str:
        digest = _sha256(value, "isolation_policy_sha256")
        if (
            self.trust_class == "production_root"
            and digest == IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256
        ):
            raise HotpotQAAuthorityBlocked(
                "production HotpotQA authority rejects the implementation-only "
                "isolation policy digest"
            )
        return digest

    def _write_receipt(
        self,
        *,
        stem: str,
        body: dict[str, Any],
    ) -> HotpotQAAuthorityReceipt:
        payload = {
            **body,
            "trust_class": self.trust_class,
        }
        signed = {
            **payload,
            "integrity": {
                "algorithm": "hmac-sha256",
                "authority_id": self.authority_id,
                "signature": self._signature(payload),
            },
        }
        content = (
            json.dumps(signed, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        path = self.receipt_root / f"{stem}.json"
        if path.exists() or path.is_symlink():
            try:
                metadata = path.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                    raise HotpotQAAuthorityBlocked(
                        f"HotpotQA authority receipt is unsafe: {path.name}"
                    )
                existing = path.read_bytes()
            except OSError as exc:
                raise HotpotQAAuthorityBlocked(
                    f"HotpotQA authority receipt cannot be verified: {path.name}"
                ) from exc
            if hmac.compare_digest(existing, content):
                return HotpotQAAuthorityReceipt(
                    receipt_path=path,
                    receipt_sha256=hashlib.sha256(content).hexdigest(),
                )
            raise HotpotQAAuthorityBlocked(
                f"HotpotQA authority receipt already exists: {path.name}"
            )
        try:
            descriptor = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError as exc:
            raise HotpotQAAuthorityBlocked(
                f"HotpotQA authority receipt already exists: {path.name}"
            ) from exc
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        directory_descriptor = os.open(self.receipt_root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
        return HotpotQAAuthorityReceipt(
            receipt_path=path,
            receipt_sha256=hashlib.sha256(content).hexdigest(),
        )

    def verify_receipt(self, path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority receipt is unavailable or invalid"
            ) from exc
        if not isinstance(payload, dict):
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority receipt must be an object"
            )
        integrity = payload.pop("integrity", None)
        if not isinstance(integrity, dict):
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority receipt has no integrity signature"
            )
        expected = self._signature(payload)
        if (
            integrity.get("algorithm") != "hmac-sha256"
            or integrity.get("authority_id") != self.authority_id
            or not hmac.compare_digest(
                str(integrity.get("signature") or ""),
                expected,
            )
        ):
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority receipt signature is invalid"
            )
        if payload.get("trust_class") != self.trust_class:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA authority receipt trust class is invalid"
            )
        return payload

    def claim_phase(
        self,
        *,
        request_id: str,
        request_sha256: str,
        job_bundle_sha256: str,
        phase: str,
        bundle_root: Path,
    ) -> HotpotQAPhaseClaim:
        request_id = _safe_component(request_id, "request_id")
        request_sha256 = _sha256(request_sha256, "request_sha256")
        job_bundle_sha256 = _sha256(job_bundle_sha256, "job_bundle_sha256")
        phase = _required(phase, "phase")
        if phase not in _PHASES:
            raise ValueError("HotpotQA authority phase is invalid")
        bundle_root_text = str(Path(bundle_root).resolve())
        claimed_at = _now()
        claim_id = "hotpotqa-claim-" + secrets.token_hex(16)
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO hotpotqa_authority_phases
                      (request_id, request_sha256, job_bundle_sha256, phase,
                       bundle_root, claim_id, state, claimed_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'claimed', ?)
                    """,
                    (
                        request_id,
                        request_sha256,
                        job_bundle_sha256,
                        phase,
                        bundle_root_text,
                        claim_id,
                        claimed_at,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise HotpotQAAuthorityBlocked(
                f"HotpotQA phase already claimed for request {request_id}: {phase}"
            ) from exc
        return HotpotQAPhaseClaim(
            request_id=request_id,
            request_sha256=request_sha256,
            job_bundle_sha256=job_bundle_sha256,
            phase=phase,
            bundle_root=bundle_root_text,
            claim_id=claim_id,
            claimed_at=claimed_at,
        )

    def _phase_row(self, claim: HotpotQAPhaseClaim) -> sqlite3.Row:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM hotpotqa_authority_phases
                WHERE request_id = ? AND phase = ?
                """,
                (claim.request_id, claim.phase),
            ).fetchone()
        if row is None or row["claim_id"] != claim.claim_id:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA phase claim is not authoritative"
            )
        return row

    def complete_phase(
        self,
        claim: HotpotQAPhaseClaim,
        *,
        worker_receipt_sha256: str,
        result_artifact_sha256: str,
        provider_attestation_sha256: str | None,
        isolation_policy_sha256: str,
    ) -> HotpotQAAuthorityReceipt:
        worker_receipt_sha256 = _sha256(
            worker_receipt_sha256,
            "worker_receipt_sha256",
        )
        result_artifact_sha256 = _sha256(
            result_artifact_sha256,
            "result_artifact_sha256",
        )
        isolation_policy_sha256 = self._isolation_policy_sha256(
            isolation_policy_sha256
        )
        if claim.phase == "prediction_without_gold":
            provider_attestation_sha256 = _sha256(
                provider_attestation_sha256,
                "provider_attestation_sha256",
            )
        elif provider_attestation_sha256 is not None:
            raise ValueError(
                "evaluation phase must not carry provider attestation"
            )
        row = self._phase_row(claim)
        if row["state"] == "claimed":
            finished_at = _now()
            with self._connect() as conn:
                updated = conn.execute(
                    """
                    UPDATE hotpotqa_authority_phases
                    SET state = 'completing', finished_at = ?,
                        worker_receipt_sha256 = ?, result_artifact_sha256 = ?,
                        provider_attestation_sha256 = ?,
                        isolation_policy_sha256 = ?
                    WHERE request_id = ? AND phase = ? AND claim_id = ?
                      AND state = 'claimed'
                    """,
                    (
                        finished_at,
                        worker_receipt_sha256,
                        result_artifact_sha256,
                        provider_attestation_sha256,
                        isolation_policy_sha256,
                        claim.request_id,
                        claim.phase,
                        claim.claim_id,
                    ),
                ).rowcount
            if updated != 1:
                row = self._phase_row(claim)
            else:
                row = self._phase_row(claim)
        if row["state"] != "completing":
            raise HotpotQAAuthorityBlocked(
                "HotpotQA phase is not in a completable state"
            )
        if (
            row["worker_receipt_sha256"] != worker_receipt_sha256
            or row["result_artifact_sha256"] != result_artifact_sha256
            or row["provider_attestation_sha256"] != provider_attestation_sha256
            or row["isolation_policy_sha256"] != isolation_policy_sha256
        ):
            raise HotpotQAAuthorityBlocked(
                "HotpotQA completion recovery does not match the durable claim"
            )
        finished_at = _required(row["finished_at"], "finished_at")
        receipt = self._write_receipt(
            stem=f"{claim.request_id}.{claim.phase}.completed",
            body={
                "schema_version": 2,
                "receipt_type": "hotpotqa_phase_authority",
                "request_id": claim.request_id,
                "request_sha256": claim.request_sha256,
                "job_bundle_sha256": claim.job_bundle_sha256,
                "phase": claim.phase,
                "claim_id": claim.claim_id,
                "bundle_root": claim.bundle_root,
                "state": "completed",
                "claimed_at": claim.claimed_at,
                "finished_at": finished_at,
                "worker_receipt_sha256": worker_receipt_sha256,
                "result_artifact_sha256": result_artifact_sha256,
                "provider_attestation_sha256": provider_attestation_sha256,
                "isolation_policy_sha256": isolation_policy_sha256,
            },
        )
        with self._connect() as conn:
            updated = conn.execute(
                """
                UPDATE hotpotqa_authority_phases
                SET state = 'completed', finished_at = ?,
                    worker_receipt_sha256 = ?, result_artifact_sha256 = ?,
                    provider_attestation_sha256 = ?,
                    isolation_policy_sha256 = ?,
                    authority_receipt_sha256 = ?
                WHERE request_id = ? AND phase = ? AND claim_id = ?
                  AND state = 'completing'
                """,
                (
                    finished_at,
                    worker_receipt_sha256,
                    result_artifact_sha256,
                    provider_attestation_sha256,
                    isolation_policy_sha256,
                    receipt.receipt_sha256,
                    claim.request_id,
                    claim.phase,
                    claim.claim_id,
                ),
            ).rowcount
        if updated != 1:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA phase completion transition was not atomic"
            )
        return receipt

    def fail_phase(
        self,
        claim: HotpotQAPhaseClaim,
        *,
        error_type: str,
        detail_sha256: str,
    ) -> HotpotQAAuthorityReceipt:
        error_type = _required(error_type, "error_type")
        detail_sha256 = _sha256(detail_sha256, "detail_sha256")
        row = self._phase_row(claim)
        if row["state"] == "claimed":
            finished_at = _now()
            with self._connect() as conn:
                updated = conn.execute(
                    """
                    UPDATE hotpotqa_authority_phases
                    SET state = 'failing', finished_at = ?, error_type = ?,
                        detail_sha256 = ?
                    WHERE request_id = ? AND phase = ? AND claim_id = ?
                      AND state = 'claimed'
                    """,
                    (
                        finished_at,
                        error_type,
                        detail_sha256,
                        claim.request_id,
                        claim.phase,
                        claim.claim_id,
                    ),
                ).rowcount
            if updated != 1:
                row = self._phase_row(claim)
            else:
                row = self._phase_row(claim)
        if row["state"] != "failing":
            raise HotpotQAAuthorityBlocked(
                "HotpotQA phase is not in a failable state"
            )
        if row["error_type"] != error_type or row["detail_sha256"] != detail_sha256:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA failure recovery does not match the durable claim"
            )
        finished_at = _required(row["finished_at"], "finished_at")
        receipt = self._write_receipt(
            stem=f"{claim.request_id}.{claim.phase}.failed",
            body={
                "schema_version": 1,
                "receipt_type": "hotpotqa_phase_authority",
                "request_id": claim.request_id,
                "request_sha256": claim.request_sha256,
                "job_bundle_sha256": claim.job_bundle_sha256,
                "phase": claim.phase,
                "claim_id": claim.claim_id,
                "bundle_root": claim.bundle_root,
                "state": "failed",
                "claimed_at": claim.claimed_at,
                "finished_at": finished_at,
                "error_type": error_type,
                "detail_sha256": detail_sha256,
            },
        )
        with self._connect() as conn:
            updated = conn.execute(
                """
                UPDATE hotpotqa_authority_phases
                SET state = 'failed', finished_at = ?, error_type = ?,
                    detail_sha256 = ?, authority_receipt_sha256 = ?
                WHERE request_id = ? AND phase = ? AND claim_id = ?
                  AND state = 'failing'
                """,
                (
                    finished_at,
                    error_type,
                    detail_sha256,
                    receipt.receipt_sha256,
                    claim.request_id,
                    claim.phase,
                    claim.claim_id,
                ),
            ).rowcount
        if updated != 1:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA phase failure transition was not atomic"
            )
        return receipt

    def phase_state(self, request_id: str, phase: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT state FROM hotpotqa_authority_phases
                WHERE request_id = ? AND phase = ?
                """,
                (request_id, phase),
            ).fetchone()
        return str(row["state"]) if row is not None else None

    def completed_phase_receipt(
        self,
        *,
        request_id: str,
        phase: str,
    ) -> HotpotQAAuthorityReceipt:
        request_id = _safe_component(request_id, "request_id")
        phase = _required(phase, "phase")
        if phase not in _PHASES:
            raise ValueError("HotpotQA authority phase is invalid")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM hotpotqa_authority_phases
                WHERE request_id = ? AND phase = ?
                """,
                (request_id, phase),
            ).fetchone()
        if (
            row is None
            or row["state"] != "completed"
            or not row["authority_receipt_sha256"]
        ):
            raise HotpotQAAuthorityBlocked(
                f"HotpotQA phase is not completed: {request_id}:{phase}"
            )
        path = self.receipt_root / f"{request_id}.{phase}.completed.json"
        payload = self.verify_receipt(path)
        try:
            content_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA completed phase receipt is unavailable"
            ) from exc
        try:
            isolation_policy_sha256 = self._isolation_policy_sha256(
                row["isolation_policy_sha256"]
            )
            if phase == "prediction_without_gold":
                provider_attestation_sha256 = _sha256(
                    row["provider_attestation_sha256"],
                    "provider_attestation_sha256",
                )
            else:
                provider_attestation_sha256 = row[
                    "provider_attestation_sha256"
                ]
                if provider_attestation_sha256 is not None:
                    raise ValueError(
                        "evaluation phase must not carry provider attestation"
                    )
        except ValueError as exc:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA completed phase ledger evidence is invalid"
            ) from exc
        expected = {
            "schema_version": 2,
            "receipt_type": "hotpotqa_phase_authority",
            "request_id": request_id,
            "request_sha256": row["request_sha256"],
            "job_bundle_sha256": row["job_bundle_sha256"],
            "phase": phase,
            "claim_id": row["claim_id"],
            "state": "completed",
            "worker_receipt_sha256": row["worker_receipt_sha256"],
            "result_artifact_sha256": row["result_artifact_sha256"],
            "provider_attestation_sha256": provider_attestation_sha256,
            "isolation_policy_sha256": isolation_policy_sha256,
        }
        if (
            content_sha256 != row["authority_receipt_sha256"]
            or any(payload.get(name) != value for name, value in expected.items())
        ):
            raise HotpotQAAuthorityBlocked(
                "HotpotQA completed phase receipt does not match the authority ledger"
            )
        return HotpotQAAuthorityReceipt(
            receipt_path=path,
            receipt_sha256=content_sha256,
        )

    def consume_import(
        self,
        *,
        request_id: str,
        request_sha256: str,
        prediction_receipt_sha256: str,
        evaluation_receipt_sha256: str,
        imported_run_sha256: str,
    ) -> HotpotQAAuthorityReceipt:
        request_id = _safe_component(request_id, "request_id")
        request_sha256 = _sha256(request_sha256, "request_sha256")
        prediction_receipt_sha256 = _sha256(
            prediction_receipt_sha256,
            "prediction_receipt_sha256",
        )
        evaluation_receipt_sha256 = _sha256(
            evaluation_receipt_sha256,
            "evaluation_receipt_sha256",
        )
        imported_run_sha256 = _sha256(imported_run_sha256, "imported_run_sha256")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """
                SELECT phase, state, request_sha256, authority_receipt_sha256
                FROM hotpotqa_authority_phases
                WHERE request_id = ?
                """,
                (request_id,),
            ).fetchall()
            phases = {str(row["phase"]): row for row in rows}
            prediction = phases.get("prediction_without_gold")
            evaluation = phases.get("evaluation_without_model_provider")
            if (
                prediction is None
                or evaluation is None
                or prediction["state"] != "completed"
                or evaluation["state"] != "completed"
                or prediction["request_sha256"] != request_sha256
                or evaluation["request_sha256"] != request_sha256
                or prediction["authority_receipt_sha256"]
                != prediction_receipt_sha256
                or evaluation["authority_receipt_sha256"]
                != evaluation_receipt_sha256
            ):
                raise HotpotQAAuthorityBlocked(
                    "HotpotQA import requires both authoritative completed phases"
                )
            existing = conn.execute(
                """
                SELECT * FROM hotpotqa_authority_imports
                WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()
            if existing is None:
                consumed_at = _now()
                conn.execute(
                    """
                    INSERT INTO hotpotqa_authority_imports
                      (request_id, request_sha256, prediction_receipt_sha256,
                       evaluation_receipt_sha256, imported_run_sha256, state,
                       consumed_at)
                    VALUES (?, ?, ?, ?, ?, 'claimed', ?)
                    """,
                    (
                        request_id,
                        request_sha256,
                        prediction_receipt_sha256,
                        evaluation_receipt_sha256,
                        imported_run_sha256,
                        consumed_at,
                    ),
                )
            else:
                if existing["state"] == "imported":
                    raise HotpotQAAuthorityBlocked(
                        f"HotpotQA import already consumed for request {request_id}"
                    )
                if (
                    existing["state"] != "claimed"
                    or existing["request_sha256"] != request_sha256
                    or existing["prediction_receipt_sha256"]
                    != prediction_receipt_sha256
                    or existing["evaluation_receipt_sha256"]
                    != evaluation_receipt_sha256
                    or existing["imported_run_sha256"] != imported_run_sha256
                ):
                    raise HotpotQAAuthorityBlocked(
                        "HotpotQA import recovery does not match the durable claim"
                    )
                consumed_at = _required(existing["consumed_at"], "consumed_at")
        receipt = self._write_receipt(
            stem=f"{request_id}.imported",
            body={
                "schema_version": 1,
                "receipt_type": "hotpotqa_import_authority",
                "request_id": request_id,
                "request_sha256": request_sha256,
                "prediction_receipt_sha256": prediction_receipt_sha256,
                "evaluation_receipt_sha256": evaluation_receipt_sha256,
                "imported_run_sha256": imported_run_sha256,
                "state": "imported",
                "consumed_at": consumed_at,
            },
        )
        with self._connect() as conn:
            updated = conn.execute(
                """
                UPDATE hotpotqa_authority_imports
                SET state = 'imported', authority_receipt_sha256 = ?
                WHERE request_id = ? AND state = 'claimed'
                """,
                (receipt.receipt_sha256, request_id),
            ).rowcount
        if updated != 1:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA import completion transition was not atomic"
            )
        return receipt


def create_test_hotpotqa_authority(root: Path) -> HotpotQAAuthority:
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return HotpotQAAuthority(
        key=secrets.token_bytes(32),
        trust_class="implementation_only",
        ledger_path=root / "authority.sqlite",
        receipt_root=root / "receipts",
    )


def _read_root_authority_key(path: Path) -> bytes:
    if os.geteuid() != 0:
        raise HotpotQAAuthorityBlocked(
            "HotpotQA requires a root-owned production authority"
        )
    path = Path(path)
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise HotpotQAAuthorityBlocked(
            "HotpotQA production authority key is unavailable"
        ) from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != 0
        or stat.S_IMODE(metadata.st_mode) != 0o600
    ):
        raise HotpotQAAuthorityBlocked(
            "HotpotQA production authority key must be a root-owned 0600 file"
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if opened.st_ino != metadata.st_ino or opened.st_dev != metadata.st_dev:
            raise HotpotQAAuthorityBlocked(
                "HotpotQA production authority key changed while opening"
            )
        key = os.read(descriptor, 4097)
    finally:
        os.close(descriptor)
    if len(key) < 32 or len(key) > 4096:
        raise HotpotQAAuthorityBlocked(
            "HotpotQA production authority key length is invalid"
        )
    return key


def load_production_hotpotqa_authority(
    getinfo_home: Path = Path("/opt/getinformation"),
) -> HotpotQAAuthority:
    home = Path(getinfo_home).resolve()
    key = _read_root_authority_key(
        home / "secrets" / "hotpotqa" / "authority.key"
    )
    authority = HotpotQAAuthority(
        key=key,
        trust_class="production_root",
        ledger_path=home / "data" / "hotpotqa-authority.sqlite",
        receipt_root=home / "artifacts" / "authority" / "hotpotqa",
    )
    metadata = authority.ledger_path.stat()
    if metadata.st_uid != 0 or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise HotpotQAAuthorityBlocked(
            "HotpotQA production authority ledger must be root-owned 0600"
        )
    return authority
