from __future__ import annotations

import hashlib
import hmac
import json
import threading
import weakref
from dataclasses import dataclass
from typing import Callable


class PaperAtlasConstructionIntegrityError(RuntimeError):
    """Raised when a production builder graph no longer matches its seal."""


@dataclass(frozen=True)
class _BuilderConstructionSeal:
    composition: object
    coordinator: object
    integrity_key: bytes
    dependency_fingerprint: tuple[str, ...]
    signature_sha256: str


@dataclass(frozen=True)
class _CoordinatorConstructionSeal:
    builder_object_id: int
    authority_context: object
    integrity_key: bytes
    dependency_fingerprint: tuple[str, ...]
    signature_sha256: str


def _identity(value: object) -> str:
    value_type = type(value)
    return (
        f"{value_type.__module__}.{value_type.__qualname__}:"
        f"{id(value)}"
    )


def _instruction_sha256(value: object) -> str:
    if not isinstance(value, dict):
        return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()
    records: list[dict[str, str]] = []
    for key, instruction in sorted(value.items(), key=lambda item: str(item[0])):
        records.append(
            {
                "name": str(getattr(instruction, "name", key)),
                "contract_version": str(
                    getattr(instruction, "contract_version", "")
                ),
                "instruction": str(getattr(instruction, "instruction", "")),
                "instruction_sha256": str(
                    getattr(instruction, "instruction_sha256", "")
                ),
            }
        )
    return hashlib.sha256(
        json.dumps(
            records,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _integrity_key(value: object) -> bytes:
    if type(value) is not bytes or not value:
        raise PaperAtlasConstructionIntegrityError(
            "Paper Atlas construction seal integrity key is invalid"
        )
    return value


def _coordinator_fingerprint(
    coordinator: object,
    *,
    authority_context: object,
) -> tuple[str, ...]:
    return (
        _identity(authority_context),
        str(getattr(coordinator, "gateway_state_dir", "")),
        _identity(getattr(coordinator, "model_registry", None)),
        str(
            getattr(
                getattr(coordinator, "model_registry", None),
                "config_revision",
                "",
            )
        ),
        _identity(getattr(coordinator, "tool_broker", None)),
        _identity(getattr(coordinator, "store", None)),
        hashlib.sha256(
            _integrity_key(getattr(coordinator, "integrity_key", b""))
        ).hexdigest(),
        _identity(getattr(coordinator, "instructions", None)),
        _instruction_sha256(getattr(coordinator, "instructions", None)),
        _identity(getattr(coordinator, "clock", None)),
        _identity(getattr(coordinator, "utcnow", None)),
        _identity(getattr(coordinator, "gateway_crash_hook", None)),
        _identity(getattr(coordinator, "outbox_crash_hook", None)),
        _identity(getattr(coordinator, "dependency_authority", None)),
        _identity(getattr(coordinator, "blackboard", None)),
    )


def _builder_fingerprint(
    builder: object,
    *,
    composition: object,
    coordinator: object,
) -> tuple[str, ...]:
    return (
        _identity(composition),
        _identity(coordinator),
        _identity(getattr(builder, "request_factory", None)),
        *_coordinator_fingerprint(
            coordinator,
            authority_context=composition,
        ),
    )


def _signature(
    integrity_key: bytes,
    *,
    kind: str,
    owner_object_id: int,
    dependency_fingerprint: tuple[str, ...],
) -> str:
    payload = json.dumps(
        {
            "schema": "paper-atlas-construction-v2",
            "kind": kind,
            "owner_object_id": owner_object_id,
            "dependency_fingerprint": dependency_fingerprint,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(integrity_key, payload, hashlib.sha256).hexdigest()


def _construction_seal_store() -> tuple[
    Callable[..., None],
    Callable[..., None],
    Callable[..., None],
]:
    lock = threading.RLock()
    builder_seals: weakref.WeakKeyDictionary[
        object,
        _BuilderConstructionSeal,
    ] = weakref.WeakKeyDictionary()
    coordinator_seals: weakref.WeakKeyDictionary[
        object,
        _CoordinatorConstructionSeal,
    ] = weakref.WeakKeyDictionary()
    issued_builders: weakref.WeakSet[object] = weakref.WeakSet()
    issued_coordinators: weakref.WeakSet[object] = weakref.WeakSet()

    def seal(
        *,
        builder: object,
        composition: object,
        coordinator: object,
        integrity_key: bytes,
    ) -> None:
        canonical_integrity_key = _integrity_key(integrity_key)
        builder_fingerprint = _builder_fingerprint(
            builder,
            composition=composition,
            coordinator=coordinator,
        )
        coordinator_fingerprint = _coordinator_fingerprint(
            coordinator,
            authority_context=composition,
        )
        builder_seal = _BuilderConstructionSeal(
            composition=composition,
            coordinator=coordinator,
            integrity_key=canonical_integrity_key,
            dependency_fingerprint=builder_fingerprint,
            signature_sha256=_signature(
                canonical_integrity_key,
                kind="builder",
                owner_object_id=id(builder),
                dependency_fingerprint=builder_fingerprint,
            ),
        )
        coordinator_seal = _CoordinatorConstructionSeal(
            builder_object_id=id(builder),
            authority_context=composition,
            integrity_key=canonical_integrity_key,
            dependency_fingerprint=coordinator_fingerprint,
            signature_sha256=_signature(
                canonical_integrity_key,
                kind="coordinator",
                owner_object_id=id(coordinator),
                dependency_fingerprint=coordinator_fingerprint,
            ),
        )
        with lock:
            if (
                builder in issued_builders
                or coordinator in issued_coordinators
            ):
                raise PaperAtlasConstructionIntegrityError(
                    "Paper Atlas production construction seal already exists"
                )
            issued_builders.add(builder)
            issued_coordinators.add(coordinator)
            builder_seals[builder] = builder_seal
            coordinator_seals[coordinator] = coordinator_seal

    def require_builder(
        *,
        builder: object,
        composition: object,
        coordinator: object,
    ) -> None:
        with lock:
            seal_record = builder_seals.get(builder)
        if seal_record is None:
            raise PaperAtlasConstructionIntegrityError(
                "Paper Atlas builder construction seal is missing"
            )
        fingerprint = _builder_fingerprint(
            builder,
            composition=composition,
            coordinator=coordinator,
        )
        expected = _signature(
            seal_record.integrity_key,
            kind="builder",
            owner_object_id=id(builder),
            dependency_fingerprint=fingerprint,
        )
        if (
            seal_record.composition is not composition
            or seal_record.coordinator is not coordinator
            or seal_record.dependency_fingerprint != fingerprint
            or not hmac.compare_digest(
                seal_record.signature_sha256,
                expected,
            )
        ):
            raise PaperAtlasConstructionIntegrityError(
                "Paper Atlas builder construction seal mismatch"
            )

    def require_coordinator(
        *,
        coordinator: object,
        authority_context: object,
        integrity_key: bytes,
    ) -> None:
        canonical_integrity_key = _integrity_key(integrity_key)
        with lock:
            seal_record = coordinator_seals.get(coordinator)
        if seal_record is None:
            raise PaperAtlasConstructionIntegrityError(
                "Paper Atlas coordinator construction seal is missing"
            )
        fingerprint = _coordinator_fingerprint(
            coordinator,
            authority_context=authority_context,
        )
        expected = _signature(
            seal_record.integrity_key,
            kind="coordinator",
            owner_object_id=id(coordinator),
            dependency_fingerprint=fingerprint,
        )
        if (
            seal_record.authority_context is not authority_context
            or seal_record.dependency_fingerprint != fingerprint
            or not hmac.compare_digest(
                seal_record.integrity_key,
                canonical_integrity_key,
            )
            or not hmac.compare_digest(
                seal_record.signature_sha256,
                expected,
            )
        ):
            raise PaperAtlasConstructionIntegrityError(
                "Paper Atlas coordinator construction seal mismatch"
            )

    return seal, require_builder, require_coordinator


(
    _seal_production_construction,
    require_builder_construction_seal,
    require_coordinator_construction_seal,
) = _construction_seal_store()


__all__ = [
    "PaperAtlasConstructionIntegrityError",
    "require_builder_construction_seal",
    "require_coordinator_construction_seal",
]
