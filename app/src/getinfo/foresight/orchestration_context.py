from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict
from enum import Enum
from typing import Mapping

from getinfo.dossiers.models import DossierSnapshot


def plain(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.UTC).isoformat()
    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    if hasattr(value, "__dataclass_fields__"):
        return plain(asdict(value))
    return value


def canonical_json(value: object) -> str:
    return json.dumps(
        plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def unique(values: object) -> tuple[str, ...]:
    if values in (None, ""):
        source: tuple[object, ...] = ()
    elif isinstance(values, (str, bytes)):
        source = (values,)
    else:
        try:
            source = tuple(values)  # type: ignore[arg-type]
        except TypeError:
            source = (values,)
    return tuple(
        sorted({str(item).strip() for item in source if str(item).strip()})
    )


def aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def snapshot_evidence_ids(snapshot: DossierSnapshot) -> tuple[str, ...]:
    evidence = snapshot.snapshot.get("evidence")
    if not isinstance(evidence, list):
        return ()
    return unique(
        item.get("evidence_id")
        for item in evidence
        if isinstance(item, Mapping)
    )


def canonical_foresight_context_sha256(
    *,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    context_id: str,
    evidence_ids: tuple[str, ...],
) -> str:
    """Bind one model context to one canonical snapshot and evidence set."""

    return digest(
        {
            "schema": "foresight.context_receipt.v1",
            "dossier_id": str(dossier_id).strip(),
            "snapshot_id": str(snapshot_id).strip(),
            "snapshot_sha256": str(snapshot_sha256).strip(),
            "context_id": str(context_id).strip(),
            "evidence_ids": unique(evidence_ids),
        }
    )


__all__ = [
    "aware",
    "canonical_foresight_context_sha256",
    "canonical_json",
    "digest",
    "plain",
    "snapshot_evidence_ids",
    "unique",
]
