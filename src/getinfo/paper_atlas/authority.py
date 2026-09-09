from __future__ import annotations

import json
import math
import re
import secrets
import sqlite3
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    GovernedInvocationReceipt,
    InvocationPermit,
)
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityConflict,
    EvidenceAuthorityIntegrityError,
    IdentityAuthorityIntegrityError,
    RepositoryAuthorityAttestation,
)
from getinfo.paper_atlas.identity_authority import IdentityAuthorityMixin
from getinfo.paper_atlas.integrity import (
    EvidenceReceipt,
    canonical_json,
    content_sha256,
    hmac_sha256,
    lineage_source_assertion_payload,
    lineage_source_assertion_sha256,
    normalize_privacy_scope,
    privacy_allows,
    relation_endpoint_input_payload,
    relation_pair_assertion_payload,
    relation_source_payload_sha256,
    required_text,
)
from getinfo.storage.migration_runner import apply_migrations


AuthorityPurpose = Literal[
    "identity",
    "lineage",
    "method_anatomy",
    "relation",
    "novelty",
    "opportunity",
]
PAPER_ATLAS_OPPORTUNITY_STAGE = "paper_atlas_opportunity_generation"
PAPER_ATLAS_OPPORTUNITY_CAPABILITY_CONTRACT = {
    "schema": "paper-atlas-opportunity-generation-capability.v1",
    "stage": PAPER_ATLAS_OPPORTUNITY_STAGE,
    "purpose": "generate_falsifiable_research_opportunity",
}
PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256 = content_sha256(
    PAPER_ATLAS_OPPORTUNITY_CAPABILITY_CONTRACT
)
PAPER_METHOD_SOURCE_TRANSFORM_ID = (
    "paper-method_anatomy-raw-offset-extractor.v2"
)
PAPER_OPPORTUNITY_SOURCE_TRANSFORM_ID = (
    "paper-opportunity-raw-offset-extractor.v2"
)
PAPER_IDENTITY_SOURCE_TRANSFORM_ID = (
    "paper-identity-raw-offset-extractor.v2"
)
PAPER_RELATION_SOURCE_TRANSFORM_ID = (
    "paper-relation-raw-offset-extractor.v2"
)
PAPER_METHOD_ANATOMY_TRANSFORM_ID = (
    "paper-method-anatomy-computation.v1"
)
PAPER_NOVELTY_TRANSFORM_ID = "paper-novelty-analysis.v1"
PAPER_OPPORTUNITY_TRANSFORM_ID = "paper-opportunity-derivation.v1"
PAPER_METHOD_ANATOMY_ALGORITHM_VERSION = "paper-method-anatomy-v2"
PAPER_NOVELTY_ALGORITHM_VERSION = "paper-novelty-v2"
PAPER_OPPORTUNITY_ALGORITHM_VERSION = "paper-opportunity-v2"
PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA = (
    "paper-opportunity-structural-source.v1"
)

PAPER_METHOD_COMPONENT_TYPES = (
    "problem",
    "research_question",
    "assumptions",
    "architecture",
    "objective",
    "data",
    "preprocessing",
    "training_procedure",
    "inference_procedure",
    "evaluation_protocol",
    "reported_results",
    "limitations",
    "failure_modes",
    "code_reproducibility",
)
PAPER_METHOD_SOURCE_KINDS = frozenset(
    {
        "document_chunk",
        "paper_record",
        "source_document",
    }
)
PAPER_OPPORTUNITY_SOURCE_KINDS = frozenset(
    {
        "benchmark_saturation",
        "contradiction",
        "cross_field_method_transfer",
        "dataset_gap",
        "failed_replication",
        "missing_ablation",
        "uncombined_method_components",
        "untested_scale_regime",
    }
)
PAPER_OPPORTUNITY_EVIDENCE_KINDS = frozenset(
    {
        "author_statement",
        "benchmark_record",
        "citation_record",
        "code_repository",
        "document_chunk",
        "paper_record",
        "source_document",
    }
)


def _ordered_texts(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)):
        values = (value,)
    elif isinstance(value, Iterable):
        values = tuple(value)
    else:
        values = ()
    return tuple(
        sorted(
            {
                str(item).strip()
                for item in values
                if item is not None and str(item).strip()
            }
        )
    )


def _normalized_method_text(value: object) -> str:
    return " ".join(
        re.sub(r"[^\w]+", " ", str(value or "").casefold()).split()
    )


def canonical_method_source_payload(
    value: Mapping[str, Any],
) -> dict[str, Any]:
    payload = dict(value)
    if set(payload) != {
        "chunk_id",
        "paper_id",
        "component_type",
        "chunk_index",
        "text",
        "annotations",
    }:
        raise ValueError("method source payload has an invalid schema")
    annotations = payload.get("annotations")
    if not isinstance(annotations, Mapping):
        raise ValueError("method source annotations must be a mapping")
    canonical_annotations: dict[str, object] = {}
    permitted_annotations = {
        "section",
        "author_claim",
        "combines_components",
        "component_parts",
    }
    if not set(annotations) <= permitted_annotations:
        raise ValueError("method source annotations are unsupported")
    for key, raw in annotations.items():
        values = _ordered_texts(raw)
        if not values:
            raise ValueError("method source annotations must be exact text")
        canonical_annotations[str(key)] = (
            values[0] if len(values) == 1 else list(values)
        )
    chunk_index = payload.get("chunk_index")
    component_type = str(payload.get("component_type") or "").strip()
    canonical = {
        "chunk_id": required_text(payload.get("chunk_id"), "chunk_id"),
        "paper_id": required_text(payload.get("paper_id"), "paper_id"),
        "component_type": component_type,
        "chunk_index": chunk_index,
        "text": required_text(payload.get("text"), "text"),
        "annotations": canonical_annotations,
    }
    if (
        component_type not in PAPER_METHOD_COMPONENT_TYPES
        or isinstance(chunk_index, bool)
        or not isinstance(chunk_index, int)
        or chunk_index < 0
        or payload != canonical
    ):
        raise ValueError("method source payload is not canonical")
    return canonical


def method_anatomy_claim_payload(
    *,
    paper_id: str,
    dossier_id: str,
    privacy_scope: str,
    source_receipts: Sequence[EvidenceReceipt],
) -> dict[str, object]:
    grouped: dict[str, list[tuple[EvidenceReceipt, dict[str, Any]]]] = {}
    for receipt in source_receipts:
        payload = canonical_method_source_payload(receipt.claim_payload)
        grouped.setdefault(payload["component_type"], []).append(
            (receipt, payload)
        )

    components: list[dict[str, object]] = []
    for component_type, rows in sorted(grouped.items()):
        ordered = sorted(
            rows,
            key=lambda row: (
                int(row[1]["chunk_index"]),
                str(row[1]["chunk_id"]),
            ),
        )
        chunk_ids = _ordered_texts(
            row[1]["chunk_id"] for row in ordered
        )
        annotations: dict[str, object] = {}
        for key in (
            "section",
            "author_claim",
            "combines_components",
            "component_parts",
        ):
            values = _ordered_texts(
                value
                for _, payload in ordered
                for value in (
                    payload["annotations"].get(key)
                    if isinstance(
                        payload["annotations"].get(key),
                        Sequence,
                    )
                    and not isinstance(
                        payload["annotations"].get(key),
                        (str, bytes),
                    )
                    else (payload["annotations"].get(key),)
                )
            )
            if values:
                annotations[key] = (
                    values[0] if len(values) == 1 else list(values)
                )
        component = {
            "component_id": (
                "method-component-"
                + content_sha256(
                    [paper_id, component_type, chunk_ids]
                )[:20]
            ),
            "paper_id": paper_id,
            "component_type": component_type,
            "text": "\n\n".join(
                str(payload["text"])
                for _, payload in ordered
            ),
            "chunk_ids": list(chunk_ids),
            "evidence_ids": list(
                _ordered_texts(receipt.id for receipt, _ in ordered)
            ),
            "annotations": annotations,
        }
        components.append(
            {
                **component,
                "component_sha256": content_sha256(component),
            }
        )
    evidence_ids = _ordered_texts(
        receipt.id for receipt in source_receipts
    )
    return {
        "paper_id": paper_id,
        "dossier_id": dossier_id,
        "privacy_scope": privacy_scope,
        "components": components,
        "missing_components": [
            component_type
            for component_type in PAPER_METHOD_COMPONENT_TYPES
            if component_type not in grouped
        ],
        "evidence_ids": list(evidence_ids),
        "blockers": [],
    }


_OPPORTUNITY_STRUCTURAL_REQUIRED_FIELDS = frozenset(
    {
        "signal_id",
        "source_kind",
        "subject",
        "gap",
        "baseline",
        "candidate",
        "metric",
        "metric_id",
        "mechanism_id",
        "decision_threshold",
        "threshold",
        "mechanism_probe",
        "data",
        "code",
        "compute_estimate",
        "failure_modes",
        "expires_at",
    }
)
_OPPORTUNITY_STRUCTURAL_OPTIONAL_FIELDS = frozenset(
    {
        "outcome_predicates",
        "uncertainty",
    }
)
_OPPORTUNITY_STRUCTURAL_TEXT_FIELDS = frozenset(
    {
        "signal_id",
        "source_kind",
        "subject",
        "gap",
        "baseline",
        "candidate",
        "metric",
        "metric_id",
        "mechanism_id",
        "decision_threshold",
        "data",
        "code",
        "compute_estimate",
        "expires_at",
    }
)


def canonical_opportunity_structural_input(
    value: Mapping[str, Any],
) -> dict[str, Any]:
    payload = json.loads(canonical_json(dict(value)))
    fields = set(payload)
    if (
        not _OPPORTUNITY_STRUCTURAL_REQUIRED_FIELDS <= fields
        or not fields
        <= (
            _OPPORTUNITY_STRUCTURAL_REQUIRED_FIELDS
            | _OPPORTUNITY_STRUCTURAL_OPTIONAL_FIELDS
        )
        or any(
            not str(payload.get(field) or "").strip()
            for field in _OPPORTUNITY_STRUCTURAL_TEXT_FIELDS
        )
        or payload.get("source_kind")
        not in PAPER_OPPORTUNITY_SOURCE_KINDS
        or not isinstance(payload.get("threshold"), dict)
        or not payload["threshold"]
        or not isinstance(payload.get("mechanism_probe"), dict)
        or not payload["mechanism_probe"]
        or not isinstance(payload.get("failure_modes"), list)
        or not payload["failure_modes"]
        or any(
            not isinstance(item, str) or not item.strip()
            for item in payload["failure_modes"]
        )
    ):
        raise ValueError(
            "opportunity structural input has an invalid schema"
        )
    if (
        "outcome_predicates" in payload
        and (
            not isinstance(payload["outcome_predicates"], dict)
            or not payload["outcome_predicates"]
        )
    ):
        raise ValueError(
            "opportunity structural input has invalid outcome predicates"
        )
    if "uncertainty" in payload:
        uncertainty = payload["uncertainty"]
        if (
            isinstance(uncertainty, bool)
            or not isinstance(uncertainty, (int, float))
            or not math.isfinite(float(uncertainty))
            or not 0.0 <= float(uncertainty) <= 1.0
        ):
            raise ValueError(
                "opportunity structural input has invalid uncertainty"
            )
    payload["failure_modes"] = list(
        _ordered_texts(payload["failure_modes"])
    )
    return payload


def canonical_opportunity_source_payload(
    value: Mapping[str, Any],
) -> dict[str, Any]:
    payload = json.loads(canonical_json(dict(value)))
    if payload.get("schema") == PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA:
        if set(payload) != {
            "schema",
            "assertion_type",
            "source_kind",
            "structural_input",
        } or not isinstance(payload.get("structural_input"), dict):
            raise ValueError(
                "opportunity structural source has an invalid schema"
            )
        structural_input = canonical_opportunity_structural_input(
            payload["structural_input"]
        )
        canonical: dict[str, Any] = {
            "schema": PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA,
            "assertion_type": "deterministic_structural_input",
            "source_kind": structural_input["source_kind"],
            "structural_input": structural_input,
        }
        if (
            payload.get("source_kind") not in PAPER_OPPORTUNITY_SOURCE_KINDS
            or payload != canonical
        ):
            raise ValueError(
                "opportunity structural source is not canonical"
            )
        return canonical
    if set(payload) != {
        "schema",
        "assertion_type",
        "source_kind",
        "observation",
    }:
        raise ValueError(
            "opportunity source observation has an invalid schema"
        )
    canonical = {
        "schema": "paper-opportunity-source-observation.v2",
        "assertion_type": "source_observation",
        "source_kind": required_text(
            payload.get("source_kind"),
            "source_kind",
        ),
        "observation": required_text(
            payload.get("observation"),
            "observation",
        ),
    }
    if (
        canonical["source_kind"] not in PAPER_OPPORTUNITY_SOURCE_KINDS
        or payload != canonical
    ):
        raise ValueError(
            "opportunity source observation is not canonical"
        )
    return canonical


def is_exact_method_source_receipt(
    receipt: EvidenceReceipt,
    *,
    dossier_id: str,
    privacy_scope: str,
    paper_id: str,
    chunk_id: str | None = None,
) -> bool:
    try:
        payload = canonical_method_source_payload(
            receipt.claim_payload
        )
    except (TypeError, ValueError):
        return False
    return (
        receipt.authorized is True
        and receipt.authorization_scope == "method_anatomy"
        and receipt.receipt_type == "source"
        and receipt.transform_id == PAPER_METHOD_SOURCE_TRANSFORM_ID
        and receipt.extraction_id is not None
        and receipt.purpose == "method_anatomy"
        and receipt.kind in PAPER_METHOD_SOURCE_KINDS
        and receipt.dossier_id == dossier_id
        and privacy_allows(receipt.privacy_scope, privacy_scope)
        and receipt.subject_id == paper_id
        and receipt.object_id == payload["chunk_id"]
        and (
            chunk_id is None
            or receipt.object_id == chunk_id
        )
        and receipt.predicate == "method_component"
        and payload["paper_id"] == paper_id
        and receipt.claim_payload_sha256 == content_sha256(payload)
    )


def is_exact_opportunity_source_receipt(
    receipt: EvidenceReceipt,
    *,
    dossier_id: str,
    privacy_scope: str,
    source_kind: str | None = None,
    opportunity_id: str | None = None,
) -> bool:
    try:
        payload = canonical_opportunity_source_payload(
            receipt.claim_payload
        )
    except (TypeError, ValueError):
        return False
    return (
        receipt.authorized is True
        and receipt.authorization_scope == "opportunity"
        and receipt.receipt_type == "source"
        and receipt.transform_id == PAPER_OPPORTUNITY_SOURCE_TRANSFORM_ID
        and receipt.extraction_id is not None
        and receipt.purpose == "opportunity"
        and receipt.kind in PAPER_OPPORTUNITY_EVIDENCE_KINDS
        and receipt.dossier_id == dossier_id
        and privacy_allows(receipt.privacy_scope, privacy_scope)
        and receipt.predicate == payload["source_kind"]
        and (
            source_kind is None
            or payload["source_kind"] == source_kind
        )
        and (
            opportunity_id is None
            or receipt.object_id == opportunity_id
        )
        and receipt.claim_payload_sha256 == content_sha256(payload)
    )


def is_exact_opportunity_structural_source_receipt(
    receipt: EvidenceReceipt,
    *,
    dossier_id: str,
    privacy_scope: str,
    source_kind: str | None = None,
    opportunity_id: str | None = None,
) -> bool:
    if not is_exact_opportunity_source_receipt(
        receipt,
        dossier_id=dossier_id,
        privacy_scope=privacy_scope,
        source_kind=source_kind,
        opportunity_id=opportunity_id,
    ):
        return False
    payload = dict(receipt.claim_payload)
    structural_input = payload.get("structural_input")
    try:
        canonical = canonical_opportunity_structural_input(
            structural_input
            if isinstance(structural_input, Mapping)
            else {}
        )
    except (TypeError, ValueError):
        return False
    return (
        payload.get("schema")
        == PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA
        and payload.get("assertion_type")
        == "deterministic_structural_input"
        and payload.get("source_kind") == canonical["source_kind"]
        and receipt.object_id == canonical["signal_id"]
    )


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, Mapping):
        return dict(row)
    description = cursor.description or ()
    names = [
        str(getattr(column, "name", column[0]))
        for column in description
    ]
    return dict(zip(names, row, strict=True))


_SOURCE_BINDING_DECODERS = {
    "boolean",
    "empty_array",
    "empty_object",
    "integer",
    "json_scalar",
    "null",
    "number",
    "text",
    "text_casefold",
}
_CLAIM_LEAF = object()


def _json_pointer_segments(pointer: str) -> tuple[str, ...]:
    if (
        not pointer.startswith("/")
        or pointer == "/"
        or re.search(r"~(?![01])", pointer)
    ):
        raise EvidenceAuthorityIntegrityError(
            "source binding has an invalid JSON pointer"
        )
    return tuple(
        part.replace("~1", "/").replace("~0", "~")
        for part in pointer[1:].split("/")
    )


def _decode_source_scalar(source_text: str, decoder: str) -> object:
    if decoder == "empty_array":
        if source_text != "[]":
            raise EvidenceAuthorityIntegrityError(
                "empty-array source binding is invalid"
            )
        return []
    if decoder == "empty_object":
        if source_text != "{}":
            raise EvidenceAuthorityIntegrityError(
                "empty-object source binding is invalid"
            )
        return {}
    if decoder in {"text", "text_casefold"}:
        if not source_text or source_text != source_text.strip():
            raise EvidenceAuthorityIntegrityError(
                "raw text source binding must be non-empty and exact"
            )
        return (
            source_text.casefold()
            if decoder == "text_casefold"
            else source_text
        )
    if decoder == "integer":
        if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", source_text) is None:
            raise EvidenceAuthorityIntegrityError(
                "integer source binding is invalid"
            )
        return int(source_text)
    if decoder == "number":
        try:
            value = float(source_text)
        except ValueError as exc:
            raise EvidenceAuthorityIntegrityError(
                "number source binding is invalid"
            ) from exc
        if not math.isfinite(value):
            raise EvidenceAuthorityIntegrityError(
                "number source binding must be finite"
            )
        return value
    if decoder == "boolean":
        if source_text not in {"true", "false"}:
            raise EvidenceAuthorityIntegrityError(
                "boolean source binding is invalid"
            )
        return source_text == "true"
    if decoder == "null":
        if source_text != "null":
            raise EvidenceAuthorityIntegrityError(
                "null source binding is invalid"
            )
        return None
    if decoder == "json_scalar":
        try:
            value = json.loads(source_text)
        except json.JSONDecodeError as exc:
            raise EvidenceAuthorityIntegrityError(
                "JSON scalar source binding is invalid"
            ) from exc
        if isinstance(value, (dict, list)):
            raise EvidenceAuthorityIntegrityError(
                "source bindings may decode only factual scalar leaves"
            )
        return value
    raise EvidenceAuthorityIntegrityError(
        "source binding uses an unsupported decoder"
    )


def _claim_tree_value(node: Mapping[object, Any]) -> object:
    if _CLAIM_LEAF in node:
        if len(node) != 1:
            raise EvidenceAuthorityIntegrityError(
                "source binding JSON pointers overlap as leaf and container"
            )
        return node[_CLAIM_LEAF]
    keys = tuple(str(key) for key in node)
    numeric = tuple(
        key.isdigit() and (key == "0" or not key.startswith("0"))
        for key in keys
    )
    if keys and all(numeric):
        indexes = sorted(int(key) for key in keys)
        if indexes != list(range(len(indexes))):
            raise EvidenceAuthorityIntegrityError(
                "source binding array pointers must be contiguous"
            )
        return [
            _claim_tree_value(node[str(index)])
            for index in indexes
        ]
    if any(numeric):
        raise EvidenceAuthorityIntegrityError(
            "source binding container mixes object and array pointers"
        )
    return {
        key: _claim_tree_value(node[key])
        for key in sorted(keys)
    }


def _claim_from_raw_source_bindings(
    *,
    source_text: str,
    source_chunk_version_id: str,
    source_content_sha256: str,
    span_start: int,
    span_end: int,
    source_bindings: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], tuple[dict[str, Any], ...]]:
    if not source_bindings:
        raise EvidenceAuthorityIntegrityError(
            "source extraction requires factual raw-source offset bindings"
        )

    tree: dict[object, Any] = {}
    resolved: list[dict[str, Any]] = []
    pointers: set[str] = set()
    for raw_binding in source_bindings:
        if not isinstance(raw_binding, Mapping):
            raise EvidenceAuthorityIntegrityError(
                "source binding must be a mapping"
            )
        pointer = str(raw_binding.get("json_pointer") or "")
        if pointer in pointers:
            raise EvidenceAuthorityIntegrityError(
                f"duplicate source binding JSON pointer: {pointer}"
            )
        pointers.add(pointer)
        segments = _json_pointer_segments(pointer)
        start = raw_binding.get("span_start")
        end = raw_binding.get("span_end")
        decoder = str(raw_binding.get("decoder") or "")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < span_start
            or end <= start
            or end > span_end
            or decoder not in _SOURCE_BINDING_DECODERS
        ):
            raise EvidenceAuthorityIntegrityError(
                "source binding has invalid immutable raw offsets"
            )
        bound_text = source_text[start:end]
        decoded = _decode_source_scalar(bound_text, decoder)
        node: dict[object, Any] = tree
        for segment in segments:
            if _CLAIM_LEAF in node:
                raise EvidenceAuthorityIntegrityError(
                    "source binding JSON pointers overlap"
                )
            child = node.setdefault(segment, {})
            if not isinstance(child, dict):
                raise EvidenceAuthorityIntegrityError(
                    "source binding JSON pointers conflict"
                )
            node = child
        if node:
            raise EvidenceAuthorityIntegrityError(
                "source binding JSON pointers conflict"
            )
        node[_CLAIM_LEAF] = decoded
        resolved.append(
            {
                "binding_kind": "raw_source_offset",
                "json_pointer": pointer,
                "source_chunk_version_id": source_chunk_version_id,
                "source_content_sha256": source_content_sha256,
                "span_start": start,
                "span_end": end,
                "source_text": bound_text,
                "decoder": decoder,
                "decoded_value": decoded,
            }
        )
    claim = _claim_tree_value(tree)
    if not isinstance(claim, dict) or not claim:
        raise EvidenceAuthorityIntegrityError(
            "source bindings must construct a non-empty claim object"
        )
    return claim, tuple(
        sorted(resolved, key=lambda item: str(item["json_pointer"]))
    )


def _journal_receipt_matches_permit(
    receipt: GovernedInvocationReceipt,
    permit: InvocationPermit,
) -> bool:
    created = datetime.fromisoformat(
        receipt.created_at.replace("Z", "+00:00")
    ).astimezone(UTC)
    issued = datetime.fromisoformat(
        permit.issued_at.replace("Z", "+00:00")
    ).astimezone(UTC)
    expires = datetime.fromisoformat(
        permit.expires_at.replace("Z", "+00:00")
    ).astimezone(UTC)
    return (
        receipt.stage == permit.stage
        and receipt.dossier_id == permit.dossier_id
        and receipt.snapshot_id == permit.snapshot_id
        and receipt.snapshot_sha256 == permit.snapshot_sha256
        and receipt.context_id == permit.context_id
        and receipt.context_receipt_sha256
        == permit.context_receipt_sha256
        and receipt.evidence_ids == permit.evidence_ids
        and receipt.provider == permit.provider
        and receipt.model == permit.model
        and receipt.capability_contract_sha256
        == permit.capability_contract_sha256
        and receipt.config_revision == permit.config_revision
        and receipt.gateway_id == permit.gateway_id
        and receipt.permit_signature == permit.signature
        and receipt.candidate_sha256 == permit.candidate_sha256
        and issued <= created <= expires
    )


def _require_paper_atlas_opportunity_journal_contract(
    receipt: GovernedInvocationReceipt,
    permit: InvocationPermit,
) -> None:
    if (
        not _journal_receipt_matches_permit(receipt, permit)
        or receipt.stage != PAPER_ATLAS_OPPORTUNITY_STAGE
        or permit.stage != PAPER_ATLAS_OPPORTUNITY_STAGE
        or receipt.capability_contract_sha256
        != PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
        or permit.capability_contract_sha256
        != PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
    ):
        raise EvidenceAuthorityIntegrityError(
            "Paper Atlas opportunity journal purpose mismatch"
        )


def _merge_extraction_claim(
    governed: Mapping[str, Any],
    extracted: Mapping[str, Any],
) -> dict[str, Any]:
    merged = json.loads(canonical_json(dict(governed)))
    for key, value in extracted.items():
        if (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(value, Mapping)
        ):
            merged[key] = _merge_extraction_claim(
                merged[key],
                value,
            )
            continue
        if key in merged and merged[key] != value:
            raise EvidenceAuthorityIntegrityError(
                f"extracted source leaf conflicts with governed field: {key}"
            )
        merged[key] = value
    return merged


class RepositoryPaperAuthority(IdentityAuthorityMixin):
    """One issuer-bound authority for Paper Atlas evidence and identity."""

    repository_backed = True

    def __init__(
        self,
        database: Any,
        *,
        dialect: Literal["sqlite", "postgres"],
        issuer_id: str,
        signing_key: bytes,
        apply_schema: bool = False,
        invocation_journal: GovernedInvocationJournal | None = None,
    ) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self._database = database
        self.dialect = dialect
        self.issuer_id = required_text(issuer_id, "issuer_id")
        if not signing_key:
            raise ValueError("authority signing_key is required")
        self._signing_key = bytes(signing_key)
        if (
            invocation_journal is not None
            and type(invocation_journal) is not GovernedInvocationJournal
        ):
            raise TypeError(
                "paper authority requires a trusted GovernedInvocationJournal"
            )
        self._trusted_invocation_journal = invocation_journal
        (
            self._database_name,
            self._schema_name,
            self._search_path,
        ) = self._read_repository_namespace()
        if dialect == "sqlite":
            if not isinstance(database, (sqlite3.Connection, str, Path)):
                raise TypeError(
                    "SQLite authority requires a connection or database path"
                )
            with self._connection() as connection:
                connection.execute("PRAGMA foreign_keys = ON")
                if apply_schema:
                    apply_migrations(connection)
                self._require_schema(connection)
        else:
            if apply_schema:
                self._require_postgres_idle(
                    "paper authority schema application"
                )
                apply_migrations(database)
                self._require_postgres_idle(
                    "paper authority schema application"
                )
            with self._read_transaction() as executor:
                self._require_schema(executor)
        self._repository_uuid = self._ensure_repository_identity()
        self._authority_instance_id = secrets.token_hex(24)
        self._repository_attestation = self._issue_repository_attestation()

    def _read_repository_namespace(self) -> tuple[str, str, str]:
        if self.dialect == "sqlite":
            return ("sqlite", "main", "main")
        try:
            with self._read_transaction() as cursor:
                cursor.execute(
                    """
                    SELECT current_database(), current_schema(),
                           current_setting('search_path')
                    """
                )
                row = cursor.fetchone()
        except Exception as exc:
            raise EvidenceAuthorityIntegrityError(
                "paper authority could not resolve PostgreSQL namespace"
            ) from exc
        if row is None or any(value is None for value in row):
            raise EvidenceAuthorityIntegrityError(
                "paper authority requires a resolved PostgreSQL namespace"
            )
        return tuple(str(value) for value in row)  # type: ignore[return-value]

    def _ensure_repository_identity(self) -> str:
        namespace = "getinformation.paper-atlas"
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_atlas_repository_identity
                      (namespace, repository_uuid, database_name, schema_name,
                       search_path, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(namespace) DO NOTHING
                    """
                ),
                (
                    namespace,
                    str(uuid.uuid4()),
                    self._database_name,
                    self._schema_name,
                    self._search_path,
                    datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                ),
            )
            row = self._execute_one(
                executor,
                """
                SELECT repository_uuid, database_name, schema_name, search_path
                FROM paper_atlas_repository_identity
                WHERE namespace = ?
                """,
                (namespace,),
            )
        if row is None:
            raise EvidenceAuthorityIntegrityError(
                "paper atlas repository identity could not be established"
            )
        persisted_namespace = (
            str(row.get("database_name") or ""),
            str(row.get("schema_name") or ""),
            str(row.get("search_path") or ""),
        )
        if persisted_namespace != (
            self._database_name,
            self._schema_name,
            self._search_path,
        ):
            raise EvidenceAuthorityIntegrityError(
                "paper atlas repository namespace identity mismatch"
            )
        try:
            return str(uuid.UUID(str(row["repository_uuid"])))
        except (KeyError, ValueError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "paper atlas repository UUID is invalid"
            ) from exc

    def _repository_binding_sha256(self) -> str:
        return content_sha256(
            {
                "dialect": self.dialect,
                "repository_uuid": self._repository_uuid,
                "namespace": "getinformation.paper-atlas",
                "database_name": self._database_name,
                "schema_name": self._schema_name,
                "search_path": self._search_path,
                "schema_version": 16,
                "invocation_journal_binding": (
                    None
                    if self._trusted_invocation_journal is None
                    else content_sha256(
                        {
                            "implementation": (
                                "GovernedInvocationJournal"
                            ),
                            "object_id": id(
                                self._trusted_invocation_journal
                            ),
                            "path": str(
                                self._trusted_invocation_journal.path
                                .expanduser()
                                .resolve()
                            ),
                        }
                    )
                ),
            }
        )

    def _issue_repository_attestation(
        self,
    ) -> RepositoryAuthorityAttestation:
        body = {
            "capability_version": "paper-authority-v1",
            "issuer_id": self.issuer_id,
            "dialect": self.dialect,
            "schema_version": 16,
            "repository_uuid": self._repository_uuid,
            "database_name": self._database_name,
            "schema_name": self._schema_name,
            "search_path": self._search_path,
            "authority_instance_id": self._authority_instance_id,
            "repository_binding_sha256": self._repository_binding_sha256(),
        }
        attestation_sha256 = content_sha256(body)
        return RepositoryAuthorityAttestation.model_validate(
            {
                **body,
                "attestation_sha256": attestation_sha256,
                "signature_sha256": hmac_sha256(
                    self._signing_key,
                    {
                        "purpose": "repository_authority_attestation",
                        "attestation_sha256": attestation_sha256,
                        "body": body,
                    },
                ),
            }
        )

    def _verify_repository_attestation(
        self,
        attestation: RepositoryAuthorityAttestation,
    ) -> None:
        body = attestation.model_dump(
            mode="json",
            exclude={"attestation_sha256", "signature_sha256"},
        )
        expected_sha256 = content_sha256(body)
        expected_signature = hmac_sha256(
            self._signing_key,
            {
                "purpose": "repository_authority_attestation",
                "attestation_sha256": expected_sha256,
                "body": body,
            },
        )
        valid = (
            attestation.capability_version == "paper-authority-v1"
            and attestation.issuer_id == self.issuer_id
            and attestation.dialect == self.dialect
            and attestation.schema_version == 16
            and attestation.repository_uuid == self._repository_uuid
            and attestation.database_name == self._database_name
            and attestation.schema_name == self._schema_name
            and attestation.search_path == self._search_path
            and attestation.authority_instance_id
            == self._authority_instance_id
            and attestation.repository_binding_sha256
            == self._repository_binding_sha256()
            and attestation.attestation_sha256 == expected_sha256
            and secrets.compare_digest(
                attestation.signature_sha256,
                expected_signature,
            )
        )
        if not valid:
            raise EvidenceAuthorityIntegrityError(
                "repository authority attestation is invalid"
            )

    @property
    def repository_attestation(self) -> RepositoryAuthorityAttestation:
        if self.dialect == "sqlite":
            with self._connection() as connection:
                self._require_schema(connection)
                self._verify_repository_namespace(connection)
        else:
            with self._read_transaction() as executor:
                self._require_schema(executor)
                self._verify_repository_namespace(executor)
        self._verify_repository_attestation(self._repository_attestation)
        return self._repository_attestation

    def verify_repository_executor(self, executor: Any) -> None:
        """Verify an operation's actual repository connection namespace."""

        self._verify_repository_namespace(executor)
        self._verify_repository_attestation(self._repository_attestation)

    def _verify_repository_namespace(self, executor: Any) -> None:
        if self.dialect == "postgres":
            executor.execute(
                """
                SELECT current_database(), current_schema(),
                       current_setting('search_path')
                """
            )
            namespace_row = executor.fetchone()
            if namespace_row is None:
                raise EvidenceAuthorityIntegrityError(
                    "repository namespace binding could not be resolved"
                )
            current_namespace = tuple(str(value) for value in namespace_row)
        else:
            current_namespace = ("sqlite", "main", "main")
        expected_namespace = (
            self._database_name,
            self._schema_name,
            self._search_path,
        )
        if current_namespace != expected_namespace:
            raise EvidenceAuthorityIntegrityError(
                "repository namespace binding changed after authority construction"
            )
        if not hasattr(self, "_repository_uuid"):
            return
        row = self._execute_one(
            executor,
            """
            SELECT repository_uuid, database_name, schema_name, search_path
            FROM paper_atlas_repository_identity
            WHERE namespace = ?
            """,
            ("getinformation.paper-atlas",),
        )
        if row is None or (
            str(row.get("repository_uuid") or ""),
            str(row.get("database_name") or ""),
            str(row.get("schema_name") or ""),
            str(row.get("search_path") or ""),
        ) != (
            self._repository_uuid,
            *expected_namespace,
        ):
            raise EvidenceAuthorityIntegrityError(
                "repository namespace binding no longer matches persisted identity"
            )

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        if self.dialect == "postgres":
            yield self._database
            return
        if isinstance(self._database, sqlite3.Connection):
            self._database.row_factory = sqlite3.Row
            yield self._database
            return
        connection = sqlite3.connect(Path(self._database), timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    def _require_schema(self, connection: Any) -> None:
        try:
            if self.dialect == "sqlite":
                row = connection.execute(
                    """
                    SELECT 1 FROM schema_migrations
                    WHERE version = 16
                    """
                ).fetchone()
            else:
                connection.execute(
                    """
                    SELECT 1 FROM schema_migrations
                    WHERE version = 16
                    """
                )
                row = connection.fetchone()
        except Exception as exc:
            raise EvidenceAuthorityIntegrityError(
                "paper authority requires migrated schema version 16"
            ) from exc
        if row is None:
            raise EvidenceAuthorityIntegrityError(
                "paper authority requires migrated schema version 16"
            )

    def _require_postgres_idle(self, operation: str) -> None:
        if self.dialect != "postgres":
            return
        info = getattr(self._database, "info", None)
        status = getattr(info, "transaction_status", None)
        if status is None:
            return
        status_name = str(getattr(status, "name", status)).upper()
        try:
            status_value = int(status)
        except (TypeError, ValueError):
            status_value = 0 if status_name == "IDLE" else -1
        if status_name != "IDLE" and status_value != 0:
            raise EvidenceAuthorityConflict(
                f"{operation} requires an idle PostgreSQL connection; "
                "caller-owned transactions are not accepted"
            )

    @contextmanager
    def _read_transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            with self._transaction() as executor:
                yield executor
            return
        self._require_postgres_idle("paper authority read")
        try:
            with self._database.transaction():
                with self._database.cursor() as cursor:
                    yield cursor
        finally:
            self._require_postgres_idle("paper authority read")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        with self._connection() as connection:
            if self.dialect == "sqlite":
                if connection.in_transaction:
                    raise EvidenceAuthorityConflict(
                        "paper_authority_requires_owned_sqlite_transaction"
                    )
                connection.execute("BEGIN IMMEDIATE")
                try:
                    self._verify_repository_namespace(connection)
                    yield connection
                    connection.commit()
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
                return
            self._require_postgres_idle("paper authority write")
            try:
                with connection.transaction():
                    with connection.cursor() as cursor:
                        self._verify_repository_namespace(cursor)
                        yield cursor
            finally:
                self._require_postgres_idle("paper authority write")

    def _execute_one(
        self,
        executor: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        cursor = executor.execute(self._sql(statement), params)
        return _row_dict(cursor, cursor.fetchone())

    def _execute_all(
        self,
        executor: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        cursor = executor.execute(self._sql(statement), params)
        return [
            _row_dict(cursor, row) or {}
            for row in cursor.fetchall()
        ]

    def _signed_evidence(
        self,
        body: Mapping[str, Any],
    ) -> EvidenceReceipt:
        normalized = EvidenceReceipt.model_validate(body).model_dump(
            mode="json",
            exclude={"receipt_sha256", "signature_sha256"},
        )
        receipt_sha256 = content_sha256(normalized)
        signature_sha256 = hmac_sha256(
            self._signing_key,
            {
                "issuer_id": self.issuer_id,
                "receipt_sha256": receipt_sha256,
                "body": normalized,
            },
        )
        return EvidenceReceipt.model_validate(
            {
                **normalized,
                "receipt_sha256": receipt_sha256,
                "signature_sha256": signature_sha256,
            }
        )

    def _verify_evidence_row(
        self,
        row: Mapping[str, Any],
    ) -> EvidenceReceipt:
        try:
            body = json.loads(str(row["payload_json"]))
            receipt = self._signed_evidence(body)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise EvidenceAuthorityIntegrityError(
                f"invalid authority receipt {row.get('id')}"
            ) from exc
        checks = {
            "id": receipt.id,
            "issuer_id": receipt.issuer_id,
            "dossier_id": receipt.dossier_id,
            "privacy_scope": receipt.privacy_scope,
            "purpose": receipt.purpose,
            "kind": receipt.kind,
            "subject_id": receipt.subject_id,
            "object_id": receipt.object_id,
            "predicate": receipt.predicate,
            "extraction_id": receipt.extraction_id,
            "source_span": receipt.source_span,
            "source_chunk_version_id": receipt.source_chunk_version_id,
            "source_content_sha256": receipt.source_content_sha256,
            "transform_receipt_sha256": receipt.transform_receipt_sha256,
            "claim_payload_sha256": receipt.claim_payload_sha256,
            "claim_sha256": receipt.claim_sha256,
            "receipt_sha256": receipt.receipt_sha256,
            "signature_sha256": receipt.signature_sha256,
        }
        for key, value in checks.items():
            if str(row.get(key) or "") != str(value or ""):
                raise EvidenceAuthorityIntegrityError(
                    f"authority receipt {receipt.id} has a {key} mismatch"
                )
        if receipt.issuer_id != self.issuer_id:
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt.id} was issued by another issuer"
            )
        if canonical_json(receipt.claim_payload) != str(row["claim_payload_json"]):
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt.id} claim payload mismatch"
            )
        if canonical_json(list(receipt.input_receipt_ids)) != str(
            row["input_receipt_ids_json"]
        ):
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt.id} input receipts mismatch"
            )
        if receipt.receipt_type == "source":
            if (
                receipt.extraction_id is None
                or receipt.transform_id is None
                or receipt.input_receipt_ids
            ):
                raise EvidenceAuthorityIntegrityError(
                    f"source authority receipt {receipt.id} is malformed"
                )
        elif receipt.receipt_type == "governed_transform":
            if (
                receipt.extraction_id is not None
                or receipt.transform_id is None
                or not receipt.input_receipt_ids
                or not receipt.authorized
            ):
                raise EvidenceAuthorityIntegrityError(
                    f"governed transform receipt {receipt.id} is malformed"
                )
        elif (
            receipt.receipt_type != "generic_derived"
            or receipt.extraction_id is not None
            or receipt.transform_id is not None
            or receipt.authorized
        ):
            raise EvidenceAuthorityIntegrityError(
                f"generic derived receipt {receipt.id} is malformed"
            )
        return receipt

    def _receipt_from_executor(
        self,
        executor: Any,
        receipt_id: str,
    ) -> EvidenceReceipt | None:
        row = self._execute_one(
            executor,
            "SELECT * FROM paper_authority_receipts WHERE id = ?",
            (receipt_id,),
        )
        if row is None:
            return None
        receipt = self._verify_evidence_row(row)
        self._verify_source_receipt_binding(executor, receipt)
        return receipt

    def _verify_source_receipt_binding(
        self,
        executor: Any,
        receipt: EvidenceReceipt,
    ) -> None:
        if receipt.extraction_id is None:
            if receipt.source_chunk_version_id is not None:
                raise EvidenceAuthorityIntegrityError(
                    f"authority receipt {receipt.id} has an orphan source version"
                )
            return
        extraction = self._execute_one(
            executor,
            """
            SELECT *
            FROM paper_source_extractions
            WHERE extraction_id = ?
            """,
            (receipt.extraction_id,),
        )
        if extraction is None:
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt.id} has no retained extraction"
            )
        verified = self._verified_source_extraction(executor, extraction)
        claim_payload = dict(verified["claim_payload"])
        expected_claim_sha256 = content_sha256(
            {
                "claim_payload_sha256": content_sha256(claim_payload),
                "source_span": str(verified["source_span"]),
                "source_content_sha256": str(
                    verified["source_content_sha256"]
                ),
                "extraction_sha256": str(verified["extraction_sha256"]),
            }
        )
        expected = {
            "receipt_type": "source",
            "dossier_id": str(verified["dossier_id"]),
            "privacy_scope": str(verified["privacy_scope"]),
            "purpose": str(verified["purpose"]),
            "kind": str(verified["kind"]),
            "subject_id": str(verified["subject_id"]),
            "object_id": str(verified["object_id"]),
            "predicate": str(verified["predicate"]),
            "source_evidence_id": str(verified["source_evidence_id"]),
            "source_document_id": str(verified["source_document_id"]),
            "document_chunk_id": str(verified["document_chunk_id"]),
            "source_chunk_version_id": str(
                verified["source_chunk_version_id"]
            ),
            "source_span": str(verified["source_span"]),
            "source_content_sha256": str(
                verified["source_content_sha256"]
            ),
            "transform_receipt_sha256": str(
                verified["transform_receipt_sha256"]
            ),
            "transform_id": str(
                verified["transform_receipt"]["transform_id"]
            ),
            "claim_payload_sha256": content_sha256(claim_payload),
            "claim_sha256": expected_claim_sha256,
        }
        actual = {
            key: getattr(receipt, key)
            for key in expected
        }
        if (
            actual != expected
            or dict(receipt.claim_payload) != claim_payload
        ):
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt.id} retained source binding mismatch"
            )

    def get_receipt(self, evidence_id: str) -> EvidenceReceipt | None:
        receipt_id = required_text(evidence_id, "evidence_id")
        with self._read_transaction() as executor:
            self._verify_repository_namespace(executor)
            return self._receipt_from_executor(executor, receipt_id)

    def verify_stored_receipt_row(
        self,
        row: Mapping[str, Any],
        *,
        executor: Any | None = None,
    ) -> EvidenceReceipt:
        """Verify a row already selected inside another repository transaction."""

        if executor is not None:
            self.verify_repository_executor(executor)
        receipt = self._verify_evidence_row(row)
        if executor is None:
            with self._read_transaction() as owned_executor:
                self._verify_repository_namespace(owned_executor)
                self._verify_source_receipt_binding(
                    owned_executor,
                    receipt,
                )
        else:
            self._verify_source_receipt_binding(executor, receipt)
        return receipt

    def _store_receipt(
        self,
        executor: Any,
        receipt: EvidenceReceipt,
    ) -> EvidenceReceipt:
        existing = self._receipt_from_executor(executor, receipt.id)
        if existing is not None:
            if existing != receipt:
                raise EvidenceAuthorityConflict(
                    f"authority receipt id conflict: {receipt.id}"
                )
            return existing
        body = receipt.model_dump(
            mode="json",
            exclude={"receipt_sha256", "signature_sha256"},
        )
        executor.execute(
            self._sql(
                """
                INSERT INTO paper_authority_receipts
                  (id, issuer_id, dossier_id, privacy_scope, purpose, kind,
                   subject_id, object_id, predicate, extraction_id,
                   source_evidence_id,
                   source_document_id, document_chunk_id,
                   source_chunk_version_id, source_span,
                   source_content_sha256, transform_receipt_sha256,
                   canonical_source_id, canonical_work_id,
                   input_receipt_ids_json, claim_payload_json,
                   claim_payload_sha256, claim_sha256, issued_at, payload_json,
                   receipt_sha256, signature_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                receipt.id,
                receipt.issuer_id,
                receipt.dossier_id,
                receipt.privacy_scope,
                receipt.purpose,
                receipt.kind,
                receipt.subject_id,
                receipt.object_id,
                receipt.predicate,
                receipt.extraction_id,
                receipt.source_evidence_id,
                receipt.source_document_id,
                receipt.document_chunk_id,
                receipt.source_chunk_version_id,
                receipt.source_span,
                receipt.source_content_sha256,
                receipt.transform_receipt_sha256,
                receipt.canonical_source_id,
                receipt.canonical_work_id,
                canonical_json(list(receipt.input_receipt_ids)),
                canonical_json(receipt.claim_payload),
                receipt.claim_payload_sha256,
                receipt.claim_sha256,
                receipt.issued_at,
                canonical_json(body),
                receipt.receipt_sha256,
                receipt.signature_sha256,
            ),
        )
        return receipt

    def _admitted_original_source(
        self,
        executor: Any,
        *,
        source_url: str,
        document_chunk_id: str,
        chunk_text: str,
        stored_content_hash: str,
        privacy_scope: str,
    ) -> dict[str, Any]:
        governed_documents = self._execute_all(
            executor,
            """
            SELECT
              record.id AS governed_document_id,
              record.source_id AS governed_source_id,
              record.privacy_scope AS governed_document_privacy_scope,
              source.lifecycle_status,
              source.privacy_scope AS governed_source_privacy_scope,
              source.admission_json
            FROM source_document_records_v2 record
            JOIN source_universe_sources source
              ON source.id = record.source_id
            WHERE record.canonical_url = ?
            ORDER BY record.id
            """,
            (source_url,),
        )
        if len(governed_documents) != 1:
            raise EvidenceAuthorityIntegrityError(
                "source evidence is not an admitted immutable original source"
            )
        governed = governed_documents[0]
        try:
            admission = json.loads(str(governed["admission_json"]))
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "source evidence is not an admitted immutable original source"
            ) from exc
        identity = (
            admission.get("identity")
            if isinstance(admission, Mapping)
            else None
        )
        lifecycle_status = str(
            governed.get("lifecycle_status") or ""
        )
        admitted_statuses = {
            "canonical_verified",
            "high_trust_active",
            "specialist_active",
        }
        if (
            not isinstance(identity, Mapping)
            or identity.get("verified") is not True
            or lifecycle_status not in admitted_statuses
            or str(admission.get("source_id") or "")
            != str(governed["governed_source_id"])
            or str(admission.get("target_status") or "")
            != lifecycle_status
        ):
            raise EvidenceAuthorityIntegrityError(
                "source evidence is not an admitted immutable original source"
            )
        for source_scope in (
            str(governed["governed_source_privacy_scope"]),
            str(governed["governed_document_privacy_scope"]),
        ):
            try:
                normalized_scope = normalize_privacy_scope(source_scope)
            except ValueError as exc:
                raise EvidenceAuthorityIntegrityError(
                    "admitted source has an invalid privacy scope"
                ) from exc
            if not privacy_allows(normalized_scope, privacy_scope):
                raise EvidenceAuthorityIntegrityError(
                    "admitted source is privacy-incompatible"
                )

        rows = self._execute_all(
            executor,
            """
            SELECT
              version.id AS governed_version_id,
              version.content_sha256 AS original_content_sha256,
              version.privacy_scope AS version_privacy_scope,
              capture.id AS capture_receipt_id,
              capture.privacy_scope AS capture_privacy_scope,
              anchor.id AS passage_anchor_id,
              anchor.start_offset,
              anchor.end_offset,
              anchor.text_sha256,
              anchor.preview_text
            FROM source_document_versions_v2 version
            JOIN source_capture_receipts_v2 capture
              ON capture.source_id = ?
             AND capture.success = 1
             AND capture.content_sha256 = version.content_sha256
            LEFT JOIN source_passage_anchors_v2 anchor
              ON anchor.document_id = version.document_id
             AND anchor.version_id = version.id
             AND anchor.anchor_key = ?
            WHERE version.document_id = ?
            ORDER BY version.version_number DESC, capture.captured_at DESC
            """,
            (
                str(governed["governed_source_id"]),
                document_chunk_id,
                str(governed["governed_document_id"]),
            ),
        )
        admitted_row: dict[str, Any] | None = None
        for row in rows:
            direct_original = (
                str(row.get("original_content_sha256") or "")
                == stored_content_hash
            )
            anchored_original = (
                str(row.get("passage_anchor_id") or "")
                and str(row.get("text_sha256") or "")
                == stored_content_hash
                and str(row.get("preview_text") or "") == chunk_text
                and int(row.get("start_offset") or 0) == 0
                and int(row.get("end_offset") or 0) == len(chunk_text)
            )
            if direct_original or anchored_original:
                admitted_row = row
                break
        if admitted_row is None:
            raise EvidenceAuthorityIntegrityError(
                "source evidence is not an admitted immutable original source"
            )
        for source_scope in (
            str(admitted_row["version_privacy_scope"]),
            str(admitted_row["capture_privacy_scope"]),
        ):
            try:
                normalized_scope = normalize_privacy_scope(source_scope)
            except ValueError as exc:
                raise EvidenceAuthorityIntegrityError(
                    "admitted source has an invalid privacy scope"
                ) from exc
            if not privacy_allows(normalized_scope, privacy_scope):
                raise EvidenceAuthorityIntegrityError(
                    "admitted source is privacy-incompatible"
                )
        admission_body = {
            "schema": "paper-source-admission.v1",
            "governed_source_id": str(
                governed["governed_source_id"]
            ),
            "governed_document_id": str(
                governed["governed_document_id"]
            ),
            "governed_version_id": str(
                admitted_row["governed_version_id"]
            ),
            "capture_receipt_id": str(
                admitted_row["capture_receipt_id"]
            ),
            "passage_anchor_id": (
                str(admitted_row["passage_anchor_id"])
                if admitted_row.get("passage_anchor_id")
                else None
            ),
            "document_chunk_id": document_chunk_id,
            "chunk_content_sha256": stored_content_hash,
            "original_content_sha256": str(
                admitted_row["original_content_sha256"]
            ),
            "admission_decision_sha256": content_sha256(admission),
        }
        return {
            **admission_body,
            "source_admission_sha256": content_sha256(admission_body),
        }

    def _source_context(
        self,
        executor: Any,
        *,
        dossier_id: str,
        source_evidence_id: str,
        privacy_scope: str,
    ) -> dict[str, Any]:
        rows = self._execute_all(
            executor,
            """
            SELECT
              de.privacy_scope AS evidence_privacy_scope,
              de.added_at,
              de.source_document_id,
              de.document_chunk_id,
              sd.id AS resolved_document_id,
              sd.source_url,
              sd.privacy_scope AS document_privacy_scope,
              dc.id AS resolved_chunk_id,
              dc.document_id AS chunk_document_id,
              dc.text AS chunk_text,
              dc.content_hash AS stored_content_hash
            FROM dossier_evidence de
            LEFT JOIN document_chunks dc ON dc.id = de.document_chunk_id
            LEFT JOIN source_documents sd
              ON sd.id = COALESCE(de.source_document_id, dc.document_id)
            WHERE de.dossier_id = ? AND de.evidence_id = ?
            ORDER BY de.id
            """,
            (dossier_id, source_evidence_id),
        )
        if len(rows) != 1:
            raise EvidenceAuthorityIntegrityError(
                "source evidence must resolve to exactly one dossier receipt"
            )
        row = rows[0]
        if (
            row["resolved_document_id"] is None
            or row["resolved_chunk_id"] is None
            or str(row["chunk_document_id"])
            != str(row["resolved_document_id"])
        ):
            raise EvidenceAuthorityIntegrityError(
                "source evidence has invalid document/chunk ownership"
            )
        evidence_scope = normalize_privacy_scope(
            row["evidence_privacy_scope"]
        )
        document_scope = normalize_privacy_scope(
            row["document_privacy_scope"]
        )
        if (
            not privacy_allows(evidence_scope, privacy_scope)
            or not privacy_allows(document_scope, privacy_scope)
        ):
            raise EvidenceAuthorityIntegrityError(
                "source evidence is privacy-incompatible"
            )
        chunk_text = str(row["chunk_text"] or "")
        stored_content_hash = str(row["stored_content_hash"] or "")
        if stored_content_hash != content_sha256(chunk_text):
            raise EvidenceAuthorityIntegrityError(
                "authoritative chunk content hash mismatch"
            )
        source_content = {
            "document_id": str(row["resolved_document_id"]),
            "chunk_id": str(row["resolved_chunk_id"]),
            "text": chunk_text,
            "stored_content_hash": stored_content_hash,
        }
        source_admission = self._admitted_original_source(
            executor,
            source_url=str(row["source_url"]),
            document_chunk_id=str(row["resolved_chunk_id"]),
            chunk_text=chunk_text,
            stored_content_hash=stored_content_hash,
            privacy_scope=privacy_scope,
        )
        return {
            **row,
            "chunk_text": chunk_text,
            "source_content_sha256": content_sha256(source_content),
            "source_admission": source_admission,
            "source_admission_sha256": source_admission[
                "source_admission_sha256"
            ],
        }

    def _verify_source_version_row(
        self,
        row: Mapping[str, Any],
    ) -> dict[str, Any]:
        source_text = str(row.get("source_text") or "")
        document_id = str(row.get("source_document_id") or "")
        chunk_id = str(row.get("document_chunk_id") or "")
        stored_content_hash = str(row.get("stored_content_hash") or "")
        source_content = {
            "document_id": document_id,
            "chunk_id": chunk_id,
            "text": source_text,
            "stored_content_hash": stored_content_hash,
        }
        expected_source_sha256 = content_sha256(source_content)
        if (
            not document_id
            or not chunk_id
            or str(row.get("source_chunk_version_id") or "")
            != "paper-source-version-" + expected_source_sha256[:32]
            or int(row.get("char_count") or 0) != len(source_text)
            or stored_content_hash != content_sha256(source_text)
            or str(row.get("source_content_sha256") or "")
            != expected_source_sha256
        ):
            raise EvidenceAuthorityIntegrityError(
                "retained source version failed content verification"
            )
        return {
            **dict(row),
            "source_text": source_text,
            "source_content_sha256": expected_source_sha256,
        }

    def _retain_source_version(
        self,
        executor: Any,
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        source_content_sha256 = str(context["source_content_sha256"])
        source_chunk_version_id = (
            "paper-source-version-" + source_content_sha256[:32]
        )
        executor.execute(
            self._sql(
                """
                INSERT INTO paper_source_chunk_versions
                  (source_chunk_version_id, source_document_id,
                   document_chunk_id, source_text, char_count,
                   stored_content_hash, source_content_sha256, retained_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_chunk_version_id) DO NOTHING
                """
            ),
            (
                source_chunk_version_id,
                str(context["resolved_document_id"]),
                str(context["resolved_chunk_id"]),
                str(context["chunk_text"]),
                len(str(context["chunk_text"])),
                str(context["stored_content_hash"]),
                source_content_sha256,
                str(context["added_at"]),
            ),
        )
        row = self._execute_one(
            executor,
            """
            SELECT *
            FROM paper_source_chunk_versions
            WHERE source_chunk_version_id = ?
            """,
            (source_chunk_version_id,),
        )
        if row is None:
            raise EvidenceAuthorityIntegrityError(
                "retained source version could not be established"
            )
        verified = self._verify_source_version_row(row)
        if (
            str(verified["source_document_id"])
            != str(context["resolved_document_id"])
            or str(verified["document_chunk_id"])
            != str(context["resolved_chunk_id"])
        ):
            raise EvidenceAuthorityIntegrityError(
                "retained source version ownership mismatch"
            )
        return verified

    def _source_version(
        self,
        executor: Any,
        source_chunk_version_id: str,
    ) -> dict[str, Any]:
        row = self._execute_one(
            executor,
            """
            SELECT *
            FROM paper_source_chunk_versions
            WHERE source_chunk_version_id = ?
            """,
            (source_chunk_version_id,),
        )
        if row is None:
            raise EvidenceAuthorityIntegrityError(
                "retained source version is missing"
            )
        return self._verify_source_version_row(row)

    @staticmethod
    def _purpose_specific_source_claim(
        *,
        purpose: AuthorityPurpose,
        claim_payload: Mapping[str, Any],
        claim_bindings: Sequence[Mapping[str, Any]],
        extraction_contract: Mapping[str, Any],
        subject_id: str,
        object_id: str,
        predicate: str,
        dossier_id: str,
        privacy_scope: str,
        document_chunk_id: str,
    ) -> dict[str, Any]:
        extracted = dict(claim_payload)
        governed = dict(extraction_contract)
        has_contract = bool(governed)
        if not extracted or not claim_bindings:
            raise EvidenceAuthorityIntegrityError(
                "purpose-specific source extraction requires raw bindings"
            )
        if purpose == "identity":
            permitted_governed = {
                "record_id",
                "source",
                "external_ids",
                "arxiv_version",
                "dossier_id",
                "privacy_scope",
            }
            if has_contract and not set(governed) <= permitted_governed:
                raise EvidenceAuthorityIntegrityError(
                    "identity extraction contract contains factual leaves"
                )
            if has_contract:
                if (
                    "external_ids" in governed
                    and governed["external_ids"] not in ([], ())
                ):
                    raise EvidenceAuthorityIntegrityError(
                        "identity extraction contract contains factual "
                        "identifier leaves"
                    )
                governed = {
                    **governed,
                    "record_id": subject_id,
                    "dossier_id": dossier_id,
                    "privacy_scope": privacy_scope,
                }
                if "arxiv_version" not in extracted:
                    governed.setdefault("arxiv_version", None)
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            required = {
                "record_id",
                "source",
                "title",
                "authors",
                "publication_date",
                "external_ids",
                "arxiv_version",
                "dossier_id",
                "privacy_scope",
            }
            if (
                set(parsed) != required
                or str(parsed.get("record_id") or "") != subject_id
                or object_id != subject_id
                or str(parsed.get("dossier_id") or "") != dossier_id
                or str(parsed.get("privacy_scope") or "") != privacy_scope
                or not str(parsed.get("source") or "").strip()
                or not str(parsed.get("title") or "").strip()
                or not isinstance(parsed.get("authors"), list)
                or not parsed["authors"]
                or not isinstance(parsed.get("external_ids"), list)
            ):
                raise EvidenceAuthorityIntegrityError(
                    "identity source extraction binding mismatch"
                )
        elif purpose == "method_anatomy":
            permitted_governed = {
                "chunk_id",
                "paper_id",
                "component_type",
                "chunk_index",
                "annotations",
            }
            if has_contract and not set(governed) <= permitted_governed:
                raise EvidenceAuthorityIntegrityError(
                    "method extraction contract contains factual text"
                )
            if has_contract:
                governed = {
                    **governed,
                    "chunk_id": document_chunk_id,
                    "paper_id": subject_id,
                }
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            annotations = parsed.get("annotations")
            permitted_annotations = {
                "section",
                "author_claim",
                "combines_components",
                "component_parts",
            }
            if (
                set(parsed)
                != {
                    "chunk_id",
                    "paper_id",
                    "component_type",
                    "chunk_index",
                    "text",
                    "annotations",
                }
                or not isinstance(annotations, dict)
                or not set(annotations) <= permitted_annotations
                or str(parsed.get("chunk_id") or "") != document_chunk_id
                or object_id != document_chunk_id
                or str(parsed.get("paper_id") or "") != subject_id
                or not str(parsed.get("component_type") or "").strip()
                or isinstance(parsed.get("chunk_index"), bool)
                or not isinstance(parsed.get("chunk_index"), int)
                or int(parsed["chunk_index"]) < 0
                or not str(parsed.get("text") or "").strip()
            ):
                raise EvidenceAuthorityIntegrityError(
                    "method source extraction schema or binding mismatch"
                )
            for key, value in annotations.items():
                values = value if isinstance(value, list) else [value]
                if (
                    not values
                    or any(
                        not isinstance(item, str) or not item.strip()
                        for item in values
                    )
                ):
                    raise EvidenceAuthorityIntegrityError(
                        f"method source annotation {key} is not exact text"
                    )
        elif purpose == "lineage":
            if has_contract and not set(governed) <= {
                "schema",
                "subject_id",
                "object_id",
                "predicate",
                "direction_policy",
            }:
                raise EvidenceAuthorityIntegrityError(
                    "lineage extraction contract contains factual leaves"
                )
            if has_contract:
                governed = {
                    **governed,
                    "schema": "paper-lineage-source-assertion.v1",
                    "subject_id": subject_id,
                    "object_id": object_id,
                    "predicate": predicate,
                }
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            try:
                canonical_lineage_claim = (
                    lineage_source_assertion_payload(
                        subject_id=parsed.get("subject_id"),
                        object_id=parsed.get("object_id"),
                        predicate=parsed.get("predicate"),
                        direction_policy=parsed.get("direction_policy"),
                        observation=parsed.get("observation"),
                    )
                )
                lineage_source_assertion_sha256(parsed)
            except ValueError as exc:
                raise EvidenceAuthorityIntegrityError(
                    "lineage source extraction schema or binding mismatch"
                ) from exc
            if (
                canonical_lineage_claim != parsed
                or canonical_lineage_claim["subject_id"] != subject_id
                or canonical_lineage_claim["object_id"] != object_id
                or canonical_lineage_claim["predicate"] != predicate
            ):
                raise EvidenceAuthorityIntegrityError(
                    "lineage source extraction schema or binding mismatch"
                )
            parsed = canonical_lineage_claim
        elif purpose == "relation":
            if has_contract and not set(governed) <= {
                "schema",
                "subject_id",
                "object_id",
                "predicate",
                "paper_id",
                "feature",
            }:
                raise EvidenceAuthorityIntegrityError(
                    "relation extraction contract contains factual leaves"
                )
            if has_contract:
                schema = str(
                    governed.get("schema")
                    or extracted.get("schema")
                    or ""
                )
                if schema == "paper-relation-pair-assertion.v1":
                    governed = {
                        **governed,
                        "schema": schema,
                        "subject_id": subject_id,
                        "object_id": object_id,
                        "predicate": predicate,
                    }
                elif schema == "paper-relation-endpoint-input.v1":
                    governed = {
                        **governed,
                        "schema": schema,
                        "paper_id": subject_id,
                        "predicate": predicate,
                    }
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            try:
                relation_source_payload_sha256(parsed)
                if parsed.get("schema") == (
                    "paper-relation-pair-assertion.v1"
                ):
                    canonical_relation_claim = (
                        relation_pair_assertion_payload(
                            subject_id=parsed.get("subject_id"),
                            object_id=parsed.get("object_id"),
                            predicate=parsed.get("predicate"),
                            observation=parsed.get("observation"),
                        )
                    )
                    binding_valid = (
                        canonical_relation_claim["subject_id"]
                        == subject_id
                        and canonical_relation_claim["object_id"]
                        == object_id
                        and canonical_relation_claim["predicate"]
                        == predicate
                    )
                else:
                    canonical_relation_claim = (
                        relation_endpoint_input_payload(
                            paper_id=parsed.get("paper_id"),
                            predicate=parsed.get("predicate"),
                            feature=parsed.get("feature"),
                            values=parsed.get("values"),
                        )
                    )
                    binding_valid = (
                        canonical_relation_claim["paper_id"]
                        == subject_id
                        and object_id == subject_id
                        and canonical_relation_claim["predicate"]
                        == predicate
                    )
            except ValueError as exc:
                raise EvidenceAuthorityIntegrityError(
                    "relation source extraction schema or binding mismatch"
                ) from exc
            if canonical_relation_claim != parsed or not binding_valid:
                raise EvidenceAuthorityIntegrityError(
                    "relation source extraction schema or binding mismatch"
                )
            parsed = canonical_relation_claim
        elif purpose == "novelty":
            if has_contract and not set(governed) <= {
                "schema",
                "focal_paper_id",
                "comparison_paper_id",
                "component_type",
                "basis",
            }:
                raise EvidenceAuthorityIntegrityError(
                    "novelty extraction contract contains factual assertion"
                )
            if has_contract:
                governed = {
                    **governed,
                    "schema": "paper-novelty-source-assertion.v1",
                    "focal_paper_id": subject_id,
                    "comparison_paper_id": object_id,
                }
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            if (
                set(parsed)
                != {
                    "schema",
                    "focal_paper_id",
                    "comparison_paper_id",
                    "component_type",
                    "basis",
                    "assertion",
                }
                or parsed.get("schema")
                != "paper-novelty-source-assertion.v1"
                or str(parsed.get("focal_paper_id") or "") != subject_id
                or str(parsed.get("comparison_paper_id") or "") != object_id
                or predicate != "novelty_delta"
                or str(parsed.get("basis") or "")
                not in {"author_statement", "deterministic_comparison"}
                or not str(parsed.get("component_type") or "").strip()
                or not str(parsed.get("assertion") or "").strip()
            ):
                raise EvidenceAuthorityIntegrityError(
                    "novelty source extraction schema or binding mismatch"
                )
        elif purpose == "opportunity":
            if has_contract and not set(governed) <= {
                "schema",
                "assertion_type",
                "source_kind",
            }:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity extraction contract contains factual observation"
                )
            if has_contract:
                governed = {
                    **governed,
                    "source_kind": predicate,
                }
                parsed = _merge_extraction_claim(governed, extracted)
            else:
                parsed = extracted
            try:
                canonical_opportunity = (
                    canonical_opportunity_source_payload(parsed)
                )
            except (TypeError, ValueError) as exc:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity source extraction must be an exact source "
                    "observation or structural input"
                ) from exc
            structural_input = canonical_opportunity.get(
                "structural_input"
            )
            if (
                canonical_opportunity != parsed
                or canonical_opportunity["source_kind"] != predicate
                or (
                    isinstance(structural_input, Mapping)
                    and str(structural_input.get("signal_id") or "")
                    != object_id
                )
            ):
                raise EvidenceAuthorityIntegrityError(
                    "opportunity source extraction schema or binding mismatch"
                )
            parsed = canonical_opportunity
        return parsed

    @classmethod
    def _replay_extraction_material(
        cls,
        *,
        purpose: AuthorityPurpose,
        version: Mapping[str, Any],
        span_start: int,
        span_end: int,
        subject_id: str,
        object_id: str,
        predicate: str,
        dossier_id: str,
        privacy_scope: str,
        source_bindings: Sequence[Mapping[str, Any]],
        extraction_contract: Mapping[str, Any],
        source_admission_sha256: str,
    ) -> tuple[
        str,
        dict[str, Any],
        tuple[dict[str, Any], ...],
        dict[str, Any],
    ]:
        source_text = str(version["source_text"])
        if (
            span_start < 0
            or span_end <= span_start
            or span_end > len(source_text)
        ):
            raise EvidenceAuthorityIntegrityError(
                "source extraction has invalid character bounds"
            )
        source_span = source_text[span_start:span_end]
        claim_payload, claim_bindings = _claim_from_raw_source_bindings(
            source_text=source_text,
            source_chunk_version_id=str(
                version["source_chunk_version_id"]
            ),
            source_content_sha256=str(
                version["source_content_sha256"]
            ),
            span_start=span_start,
            span_end=span_end,
            source_bindings=source_bindings,
        )
        claim_payload = cls._purpose_specific_source_claim(
            purpose=purpose,
            claim_payload=claim_payload,
            claim_bindings=claim_bindings,
            extraction_contract=extraction_contract,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            document_chunk_id=str(version["document_chunk_id"]),
        )
        transform_body = {
            "schema": "paper-source-extraction-transform.v1",
            "transform_id": f"paper-{purpose}-raw-offset-extractor.v2",
            "replayability": "deterministic",
            "source_chunk_version_id": str(
                version["source_chunk_version_id"]
            ),
            "source_content_sha256": str(
                version["source_content_sha256"]
            ),
            "source_admission_sha256": source_admission_sha256,
            "extraction_contract": json.loads(
                canonical_json(dict(extraction_contract))
            ),
            "extraction_contract_sha256": content_sha256(
                dict(extraction_contract)
            ),
            "span_start": span_start,
            "span_end": span_end,
            "source_span_sha256": content_sha256(source_span),
            "claim_bindings_sha256": content_sha256(claim_bindings),
            "output_claim_payload_sha256": content_sha256(claim_payload),
        }
        transform_receipt = {
            **transform_body,
            "transform_receipt_sha256": content_sha256(transform_body),
        }
        return (
            source_span,
            claim_payload,
            claim_bindings,
            transform_receipt,
        )

    def register_source_extraction(
        self,
        *,
        extraction_id: str,
        dossier_id: str,
        privacy_scope: str,
        purpose: AuthorityPurpose,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        source_evidence_id: str,
        span_start: int,
        span_end: int,
        source_bindings: Sequence[Mapping[str, Any]],
        extraction_contract: Mapping[str, Any] | None = None,
    ) -> str:
        """Construct and retain a purpose claim from immutable raw offsets."""

        extraction_id = required_text(extraction_id, "extraction_id")
        dossier_id = required_text(dossier_id, "dossier_id")
        privacy_scope = normalize_privacy_scope(privacy_scope)
        source_evidence_id = required_text(
            source_evidence_id,
            "source_evidence_id",
        )
        if purpose not in {
            "identity",
            "lineage",
            "method_anatomy",
            "relation",
            "novelty",
            "opportunity",
        }:
            raise ValueError(f"unsupported authority purpose: {purpose}")
        with self._transaction() as executor:
            context = self._source_context(
                executor,
                dossier_id=dossier_id,
                source_evidence_id=source_evidence_id,
                privacy_scope=privacy_scope,
            )
            if (
                isinstance(span_start, bool)
                or isinstance(span_end, bool)
                or not isinstance(span_start, int)
                or not isinstance(span_end, int)
            ):
                raise EvidenceAuthorityIntegrityError(
                    "source extraction has invalid character bounds"
                )
            version = self._retain_source_version(executor, context)
            (
                source_span,
                normalized_claim,
                claim_bindings,
                transform_receipt,
            ) = self._replay_extraction_material(
                purpose=purpose,
                version=version,
                span_start=span_start,
                span_end=span_end,
                subject_id=required_text(subject_id, "subject_id"),
                object_id=required_text(object_id, "object_id"),
                predicate=required_text(predicate, "predicate"),
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                source_bindings=tuple(source_bindings),
                extraction_contract=dict(extraction_contract or {}),
                source_admission_sha256=str(
                    context["source_admission_sha256"]
                ),
            )
            claim_payload_sha256 = content_sha256(normalized_claim)
            extraction_body = {
                "extraction_id": extraction_id,
                "dossier_id": dossier_id,
                "privacy_scope": privacy_scope,
                "purpose": purpose,
                "kind": required_text(kind, "kind"),
                "subject_id": required_text(subject_id, "subject_id"),
                "object_id": required_text(object_id, "object_id"),
                "predicate": required_text(predicate, "predicate"),
                "source_evidence_id": source_evidence_id,
                "source_document_id": str(context["resolved_document_id"]),
                "document_chunk_id": str(context["resolved_chunk_id"]),
                "source_chunk_version_id": str(
                    version["source_chunk_version_id"]
                ),
                "span_start": span_start,
                "span_end": span_end,
                "source_span": source_span,
                "source_content_sha256": str(
                    version["source_content_sha256"]
                ),
                "claim_payload_sha256": claim_payload_sha256,
                "claim_bindings_sha256": content_sha256(claim_bindings),
                "transform_receipt_sha256": str(
                    transform_receipt["transform_receipt_sha256"]
                ),
            }
            extraction_sha256 = content_sha256(extraction_body)
            created_at = str(context["added_at"])
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_source_extractions
                      (extraction_id, dossier_id, privacy_scope, purpose, kind,
                       subject_id, object_id, predicate, source_evidence_id,
                       source_document_id, document_chunk_id,
                       source_chunk_version_id, span_start, span_end,
                       source_span, source_content_sha256,
                       claim_payload_json, claim_payload_sha256,
                       claim_bindings_json, transform_receipt_json,
                       transform_receipt_sha256, extraction_sha256, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(extraction_id) DO NOTHING
                    """
                ),
                (
                    extraction_id,
                    dossier_id,
                    privacy_scope,
                    extraction_body["purpose"],
                    extraction_body["kind"],
                    extraction_body["subject_id"],
                    extraction_body["object_id"],
                    extraction_body["predicate"],
                    source_evidence_id,
                    extraction_body["source_document_id"],
                    extraction_body["document_chunk_id"],
                    extraction_body["source_chunk_version_id"],
                    span_start,
                    span_end,
                    source_span,
                    extraction_body["source_content_sha256"],
                    canonical_json(normalized_claim),
                    claim_payload_sha256,
                    canonical_json(claim_bindings),
                    canonical_json(transform_receipt),
                    extraction_body["transform_receipt_sha256"],
                    extraction_sha256,
                    created_at,
                ),
            )
            stored = self._execute_one(
                executor,
                """
                SELECT extraction_sha256
                FROM paper_source_extractions
                WHERE extraction_id = ?
                """,
                (extraction_id,),
            )
            if (
                stored is None
                or str(stored["extraction_sha256"]) != extraction_sha256
            ):
                raise EvidenceAuthorityConflict(
                    f"source extraction id conflict: {extraction_id}"
                )
        return extraction_id

    def _verified_source_extraction(
        self,
        executor: Any,
        extraction: Mapping[str, Any],
    ) -> dict[str, Any]:
        extraction_id = str(extraction.get("extraction_id") or "")
        try:
            purpose = str(extraction["purpose"])
            version = self._source_version(
                executor,
                str(extraction["source_chunk_version_id"]),
            )
            stored_bindings = json.loads(
                str(extraction["claim_bindings_json"])
            )
            stored_transform = json.loads(
                str(extraction["transform_receipt_json"])
            )
            if not isinstance(stored_bindings, list):
                raise ValueError("claim bindings must be a list")
            if not isinstance(stored_transform, Mapping):
                raise ValueError("transform receipt must be a mapping")
            extraction_contract = stored_transform.get(
                "extraction_contract"
            )
            if not isinstance(extraction_contract, Mapping):
                raise ValueError(
                    "transform receipt has no extraction contract"
                )
            (
                source_span,
                claim_payload,
                claim_bindings,
                transform_receipt,
            ) = self._replay_extraction_material(
                purpose=purpose,  # type: ignore[arg-type]
                version=version,
                span_start=int(extraction["span_start"]),
                span_end=int(extraction["span_end"]),
                subject_id=str(extraction["subject_id"]),
                object_id=str(extraction["object_id"]),
                predicate=str(extraction["predicate"]),
                dossier_id=str(extraction["dossier_id"]),
                privacy_scope=str(extraction["privacy_scope"]),
                source_bindings=tuple(
                    dict(item)
                    for item in stored_bindings
                    if isinstance(item, Mapping)
                ),
                extraction_contract=extraction_contract,
                source_admission_sha256=required_text(
                    stored_transform.get("source_admission_sha256"),
                    "source_admission_sha256",
                ),
            )
            stored_claim = json.loads(str(extraction["claim_payload_json"]))
        except (
            KeyError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            raise EvidenceAuthorityIntegrityError(
                f"source extraction {extraction_id} is invalid"
            ) from exc
        extraction_body = {
            "extraction_id": extraction_id,
            "dossier_id": str(extraction["dossier_id"]),
            "privacy_scope": str(extraction["privacy_scope"]),
            "purpose": purpose,
            "kind": str(extraction["kind"]),
            "subject_id": str(extraction["subject_id"]),
            "object_id": str(extraction["object_id"]),
            "predicate": str(extraction["predicate"]),
            "source_evidence_id": str(extraction["source_evidence_id"]),
            "source_document_id": str(extraction["source_document_id"]),
            "document_chunk_id": str(extraction["document_chunk_id"]),
            "source_chunk_version_id": str(
                extraction["source_chunk_version_id"]
            ),
            "span_start": int(extraction["span_start"]),
            "span_end": int(extraction["span_end"]),
            "source_span": source_span,
            "source_content_sha256": str(
                version["source_content_sha256"]
            ),
            "claim_payload_sha256": content_sha256(claim_payload),
            "claim_bindings_sha256": content_sha256(claim_bindings),
            "transform_receipt_sha256": str(
                transform_receipt["transform_receipt_sha256"]
            ),
        }
        valid = (
            str(version["source_document_id"])
            == extraction_body["source_document_id"]
            and str(version["document_chunk_id"])
            == extraction_body["document_chunk_id"]
            and str(extraction.get("source_span") or "") == source_span
            and str(extraction.get("source_content_sha256") or "")
            == extraction_body["source_content_sha256"]
            and stored_claim == claim_payload
            and str(extraction.get("claim_payload_sha256") or "")
            == extraction_body["claim_payload_sha256"]
            and stored_bindings == list(claim_bindings)
            and stored_transform == transform_receipt
            and str(extraction.get("transform_receipt_sha256") or "")
            == extraction_body["transform_receipt_sha256"]
            and str(extraction.get("extraction_sha256") or "")
            == content_sha256(extraction_body)
        )
        if not valid:
            raise EvidenceAuthorityIntegrityError(
                f"source extraction {extraction_id} failed deterministic replay"
            )
        return {
            **dict(extraction),
            "source_span": source_span,
            "claim_payload": claim_payload,
            "claim_bindings": claim_bindings,
            "transform_receipt": transform_receipt,
            "source_content_sha256": str(
                version["source_content_sha256"]
            ),
        }

    def issue_source_receipt(
        self,
        *,
        receipt_id: str,
        dossier_id: str,
        privacy_scope: str,
        purpose: AuthorityPurpose,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        source_evidence_id: str,
        extraction_id: str,
        source_span: str | None = None,
        canonical_source_id: str | None = None,
        canonical_work_id: str | None = None,
        direction_policy: str | None = None,
    ) -> EvidenceReceipt:
        receipt_id = required_text(receipt_id, "receipt_id")
        dossier_id = required_text(dossier_id, "dossier_id")
        privacy_scope = normalize_privacy_scope(privacy_scope)
        source_evidence_id = required_text(
            source_evidence_id,
            "source_evidence_id",
        )
        extraction_id = required_text(extraction_id, "extraction_id")
        if purpose not in {
            "identity",
            "lineage",
            "method_anatomy",
            "relation",
            "novelty",
            "opportunity",
        }:
            raise ValueError(f"unsupported authority purpose: {purpose}")
        with self._transaction() as executor:
            extraction = self._execute_one(
                executor,
                """
                SELECT *
                FROM paper_source_extractions
                WHERE extraction_id = ?
                """,
                (extraction_id,),
            )
            if extraction is None:
                raise EvidenceAuthorityIntegrityError(
                    "registered source extraction is required"
                )
            extraction = self._verified_source_extraction(
                executor,
                extraction,
            )
            normalized_claim = dict(extraction["claim_payload"])
            binding = {
                "dossier_id": dossier_id,
                "privacy_scope": privacy_scope,
                "purpose": purpose,
                "kind": required_text(kind, "kind"),
                "subject_id": required_text(subject_id, "subject_id"),
                "object_id": required_text(object_id, "object_id"),
                "predicate": required_text(predicate, "predicate"),
                "source_evidence_id": source_evidence_id,
                "claim_payload_sha256": content_sha256(normalized_claim),
            }
            if any(
                str(extraction[key]) != str(value)
                for key, value in binding.items()
            ):
                raise EvidenceAuthorityIntegrityError(
                    "registered source extraction binding mismatch"
                )
            registered_span = str(extraction["source_span"])
            if source_span is not None and source_span != registered_span:
                raise EvidenceAuthorityIntegrityError(
                    "source span does not match registered extraction"
                )
            source_span = registered_span
            source_content_sha256 = str(
                extraction["source_content_sha256"]
            )
            claim_payload_sha256 = binding["claim_payload_sha256"]
            claim_sha256 = content_sha256(
                {
                    "claim_payload_sha256": claim_payload_sha256,
                    "source_span": source_span,
                    "source_content_sha256": source_content_sha256,
                    "extraction_sha256": str(
                        extraction["extraction_sha256"]
                    ),
                }
            )
            body = {
                "id": receipt_id,
                "receipt_type": "source",
                "transform_id": str(
                    extraction["transform_receipt"]["transform_id"]
                ),
                "issuer_id": self.issuer_id,
                "issued_at": str(extraction["created_at"]),
                "dossier_id": dossier_id,
                "privacy_scope": privacy_scope,
                "kind": required_text(kind, "kind"),
                "authorized": True,
                "authorization_scope": purpose,
                "purpose": purpose,
                "subject_id": required_text(subject_id, "subject_id"),
                "object_id": required_text(object_id, "object_id"),
                "predicate": required_text(predicate, "predicate"),
                "source_span": source_span,
                "extraction_id": extraction_id,
                "source_evidence_id": source_evidence_id,
                "source_document_id": str(
                    extraction["source_document_id"]
                ),
                "document_chunk_id": str(
                    extraction["document_chunk_id"]
                ),
                "source_chunk_version_id": str(
                    extraction["source_chunk_version_id"]
                ),
                "source_content_sha256": source_content_sha256,
                "transform_receipt_sha256": str(
                    extraction["transform_receipt_sha256"]
                ),
                "input_receipt_ids": (),
                "claim_payload": normalized_claim,
                "claim_payload_sha256": claim_payload_sha256,
                "claim_sha256": claim_sha256,
                "canonical_source_id": (
                    required_text(canonical_source_id, "canonical_source_id")
                    if canonical_source_id
                    else None
                ),
                "canonical_work_id": (
                    required_text(canonical_work_id, "canonical_work_id")
                    if canonical_work_id
                    else None
                ),
                "direction_policy": direction_policy,
            }
            return self._store_receipt(
                executor,
                self._signed_evidence(body),
            )

    @staticmethod
    def _model_invocation_authentication_claim(
        *,
        journal_receipt: GovernedInvocationReceipt,
        journal_permit: InvocationPermit,
        retained_response: Mapping[str, Any],
        input_receipt_ids: Sequence[str],
    ) -> dict[str, Any]:
        _require_paper_atlas_opportunity_journal_contract(
            journal_receipt,
            journal_permit,
        )
        response = json.loads(canonical_json(dict(retained_response)))
        generated_design = response.get("generated_design")
        if not isinstance(generated_design, dict):
            raise EvidenceAuthorityIntegrityError(
                "retained model response must contain generated_design"
            )
        receipt_payload = journal_receipt.to_dict()
        permit_payload = journal_permit.to_dict()
        return {
            "schema": "paper-model-invocation-authentication.v1",
            "authentication": "trusted_governed_invocation_journal",
            "journal_receipt_id": journal_receipt.receipt_id,
            "journal_receipt_sha256": content_sha256(receipt_payload),
            "journal_permit_id": journal_permit.permit_id,
            "journal_permit_sha256": content_sha256(permit_payload),
            "provider": journal_receipt.provider,
            "model_id": journal_receipt.model,
            "model_call_id": journal_receipt.model_call_id,
            "dossier_id": journal_receipt.dossier_id,
            "journal_stage": journal_receipt.stage,
            "capability_contract": dict(
                PAPER_ATLAS_OPPORTUNITY_CAPABILITY_CONTRACT
            ),
            "capability_contract_sha256": (
                journal_receipt.capability_contract_sha256
            ),
            "input_receipt_ids": list(
                sorted(set(input_receipt_ids))
            ),
            "journal_receipt": receipt_payload,
            "journal_permit": permit_payload,
            "retained_response": response,
            "response_sha256": content_sha256(response),
            "generated_design_sha256": content_sha256(generated_design),
        }

    def register_model_invocation_receipt(
        self,
        *,
        journal_receipt_id: str,
        retained_response: Mapping[str, Any],
        input_receipt_ids: Sequence[str],
    ) -> dict[str, Any]:
        """Authenticate and retain one governed model response."""

        journal = self._trusted_invocation_journal
        if journal is None:
            raise EvidenceAuthorityIntegrityError(
                "trusted invocation journal is not configured"
            )
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        if not normalized_input_ids:
            raise EvidenceAuthorityIntegrityError(
                "model invocation authentication requires source receipts"
            )
        try:
            journal.verify_full_chain()
            authorized = journal.authorized_record(
                required_text(
                    journal_receipt_id,
                    "journal_receipt_id",
                )
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "trusted invocation journal failed integrity verification"
            ) from exc
        if authorized is None:
            raise EvidenceAuthorityIntegrityError(
                "model invocation has no authorized journal record"
            )
        journal_receipt, journal_permit = authorized
        _require_paper_atlas_opportunity_journal_contract(
            journal_receipt,
            journal_permit,
        )
        if (
            journal_receipt.status != "completed"
            or journal_receipt.fallback_used
            or journal_receipt.critic_status not in {"pass", "not_required"}
            or tuple(sorted(journal_receipt.evidence_ids))
            != normalized_input_ids
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation journal record is not acceptable"
            )
        input_receipts = tuple(
            self.get_receipt(receipt_id)
            for receipt_id in normalized_input_ids
        )
        if any(receipt is None for receipt in input_receipts):
            raise EvidenceAuthorityIntegrityError(
                "model invocation references a missing source receipt"
            )
        dossiers = {
            str(receipt.dossier_id)
            for receipt in input_receipts
            if receipt is not None
        }
        privacy_scopes = {
            str(receipt.privacy_scope)
            for receipt in input_receipts
            if receipt is not None
        }
        if (
            dossiers != {journal_receipt.dossier_id}
            or len(privacy_scopes) != 1
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation source receipt scope mismatch"
            )
        target_privacy_scope = next(iter(privacy_scopes))
        if any(
            receipt is None
            or not is_exact_opportunity_source_receipt(
                receipt,
                dossier_id=journal_receipt.dossier_id,
                privacy_scope=target_privacy_scope,
            )
            for receipt in input_receipts
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation requires exact replayed opportunity "
                "source receipts"
            )
        claim = self._model_invocation_authentication_claim(
            journal_receipt=journal_receipt,
            journal_permit=journal_permit,
            retained_response=retained_response,
            input_receipt_ids=normalized_input_ids,
        )
        if (
            journal_receipt.candidate_sha256
            != claim["generated_design_sha256"]
        ):
            raise EvidenceAuthorityIntegrityError(
                "retained model response does not match journal candidate"
            )
        authentication_receipt = self._issue_governed_transform_receipt(
            transform_id="paper-model-invocation-authenticator.v1",
            purpose="opportunity",
            dossier_id=journal_receipt.dossier_id,
            privacy_scope=target_privacy_scope,
            kind="authenticated_model_invocation",
            subject_id=journal_receipt.receipt_id,
            object_id=journal_receipt.receipt_id,
            predicate="authenticated_model_invocation",
            input_receipt_ids=normalized_input_ids,
            claim_payload=claim,
            algorithm_version=(
                "paper-model-invocation-authenticator.v1"
            ),
            receipt_id=(
                "paper-model-auth-"
                + content_sha256(claim)[:32]
            ),
        )
        provenance_body = {
            "schema": (
                "paper-authenticated-model-invocation-receipt.v2"
            ),
            "authentication_receipt_id": authentication_receipt.id,
            "authentication_receipt_sha256": (
                authentication_receipt.receipt_sha256
            ),
            "journal_receipt_id": journal_receipt.receipt_id,
            "provider": journal_receipt.provider,
            "model_id": journal_receipt.model,
            "model_call_id": journal_receipt.model_call_id,
            "journal_stage": journal_receipt.stage,
            "capability_contract_sha256": (
                journal_receipt.capability_contract_sha256
            ),
            "response_sha256": claim["response_sha256"],
            "generated_design_sha256": (
                claim["generated_design_sha256"]
            ),
        }
        return {
            **provenance_body,
            "invocation_receipt_sha256": content_sha256(
                provenance_body
            ),
        }

    def verify_model_invocation_provenance(
        self,
        provenance: Mapping[str, Any],
        *,
        generated_design: Mapping[str, Any],
        dossier_id: str,
        privacy_scope: str,
        input_receipt_ids: Sequence[str],
        executor: Any | None = None,
    ) -> dict[str, Any]:
        """Verify an authority-witnessed journal record and retained response."""

        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        authentication_receipt_id = required_text(
            provenance.get("authentication_receipt_id"),
            "authentication_receipt_id",
        )
        if executor is None:
            authentication_receipt = self.get_receipt(
                authentication_receipt_id
            )
        else:
            self.verify_repository_executor(executor)
            authentication_receipt = self._receipt_from_executor(
                executor,
                authentication_receipt_id,
            )
        if authentication_receipt is None:
            raise EvidenceAuthorityIntegrityError(
                "model invocation authentication receipt is missing"
            )
        if (
            authentication_receipt.receipt_sha256
            != provenance.get("authentication_receipt_sha256")
            or authentication_receipt.purpose != "opportunity"
            or authentication_receipt.kind
            != "authenticated_model_invocation"
            or authentication_receipt.receipt_type
            != "governed_transform"
            or authentication_receipt.transform_id
            != "paper-model-invocation-authenticator.v1"
            or authentication_receipt.predicate
            != "authenticated_model_invocation"
            or authentication_receipt.dossier_id != dossier_id
            or authentication_receipt.privacy_scope
            != normalize_privacy_scope(privacy_scope)
            or tuple(authentication_receipt.input_receipt_ids)
            != normalized_input_ids
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation authentication receipt binding mismatch"
            )
        if executor is None:
            input_receipts = tuple(
                self.get_receipt(receipt_id)
                for receipt_id in normalized_input_ids
            )
        else:
            input_receipts = tuple(
                self._receipt_from_executor(executor, receipt_id)
                for receipt_id in normalized_input_ids
            )
        if any(
            receipt is None
            or not is_exact_opportunity_source_receipt(
                receipt,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
            for receipt in input_receipts
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation requires exact replayed opportunity "
                "source receipts"
            )
        claim = dict(authentication_receipt.claim_payload)
        retained_response = claim.get("retained_response")
        receipt_payload = claim.get("journal_receipt")
        permit_payload = claim.get("journal_permit")
        if (
            not isinstance(retained_response, Mapping)
            or not isinstance(receipt_payload, Mapping)
            or not isinstance(permit_payload, Mapping)
        ):
            raise EvidenceAuthorityIntegrityError(
                "model invocation authentication claim is incomplete"
            )
        try:
            journal_receipt = GovernedInvocationReceipt.from_dict(
                receipt_payload
            )
            journal_permit = InvocationPermit.from_dict(permit_payload)
        except (TypeError, ValueError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "model invocation journal record is invalid"
            ) from exc
        journal = self._trusted_invocation_journal
        if journal is None:
            raise EvidenceAuthorityIntegrityError(
                "configured trusted invocation journal is missing"
            )
        try:
            journal.verify_full_chain()
            authorized = journal.authorized_record(
                journal_receipt.receipt_id
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "configured trusted invocation journal failed verification"
            ) from exc
        if authorized is None:
            raise EvidenceAuthorityIntegrityError(
                "configured trusted invocation journal has no retained record"
            )
        trusted_receipt, trusted_permit = authorized
        if (
            trusted_receipt.to_dict() != journal_receipt.to_dict()
            or trusted_permit.to_dict() != journal_permit.to_dict()
        ):
            raise EvidenceAuthorityIntegrityError(
                "configured trusted invocation journal record does not "
                "equal retained authentication material"
            )
        _require_paper_atlas_opportunity_journal_contract(
            journal_receipt,
            journal_permit,
        )
        expected_claim = self._model_invocation_authentication_claim(
            journal_receipt=journal_receipt,
            journal_permit=journal_permit,
            retained_response=retained_response,
            input_receipt_ids=normalized_input_ids,
        )
        expected_design = json.loads(
            canonical_json(dict(generated_design))
        )
        retained_design = retained_response.get("generated_design")
        provenance_body = {
            key: value
            for key, value in dict(provenance).items()
            if key != "invocation_receipt_sha256"
        }
        expected_provenance = {
            "schema": (
                "paper-authenticated-model-invocation-receipt.v2"
            ),
            "authentication_receipt_id": (
                authentication_receipt.id
            ),
            "authentication_receipt_sha256": (
                authentication_receipt.receipt_sha256
            ),
            "journal_receipt_id": journal_receipt.receipt_id,
            "provider": journal_receipt.provider,
            "model_id": journal_receipt.model,
            "model_call_id": journal_receipt.model_call_id,
            "journal_stage": journal_receipt.stage,
            "capability_contract_sha256": (
                journal_receipt.capability_contract_sha256
            ),
            "response_sha256": expected_claim["response_sha256"],
            "generated_design_sha256": (
                expected_claim["generated_design_sha256"]
            ),
        }
        valid = (
            claim == expected_claim
            and journal_receipt.status == "completed"
            and not journal_receipt.fallback_used
            and journal_receipt.critic_status
            in {"pass", "not_required"}
            and _journal_receipt_matches_permit(
                journal_receipt,
                journal_permit,
            )
            and tuple(sorted(journal_receipt.evidence_ids))
            == normalized_input_ids
            and journal_receipt.candidate_sha256
            == content_sha256(expected_design)
            and retained_design == expected_design
            and provenance_body == expected_provenance
            and provenance.get("invocation_receipt_sha256")
            == content_sha256(expected_provenance)
        )
        if not valid:
            raise EvidenceAuthorityIntegrityError(
                "model invocation provenance is not authenticated"
            )
        return expected_provenance

    def _issue_input_receipt(
        self,
        *,
        receipt_type: Literal["governed_transform", "generic_derived"],
        transform_id: str | None,
        authorized: bool,
        purpose: AuthorityPurpose,
        dossier_id: str,
        privacy_scope: str,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        input_receipt_ids: Sequence[str],
        claim_payload: Mapping[str, Any],
        algorithm_version: str,
        receipt_id: str | None = None,
    ) -> EvidenceReceipt:
        dossier_id = required_text(dossier_id, "dossier_id")
        privacy_scope = normalize_privacy_scope(privacy_scope)
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        if not normalized_input_ids:
            raise EvidenceAuthorityIntegrityError(
                "derived receipt requires input authority receipts"
            )
        with self._transaction() as executor:
            inputs: list[EvidenceReceipt] = []
            for input_id in normalized_input_ids:
                receipt = self._receipt_from_executor(executor, input_id)
                if receipt is None:
                    raise EvidenceAuthorityIntegrityError(
                        f"missing input authority receipt: {input_id}"
                    )
                if receipt.dossier_id != dossier_id:
                    raise EvidenceAuthorityIntegrityError(
                        f"cross-dossier input authority receipt: {input_id}"
                    )
                if not privacy_allows(receipt.privacy_scope, privacy_scope):
                    raise EvidenceAuthorityIntegrityError(
                        f"privacy-incompatible input authority receipt: {input_id}"
                    )
                if (
                    receipt_type == "governed_transform"
                    and receipt.receipt_type == "generic_derived"
                ):
                    raise EvidenceAuthorityIntegrityError(
                        "governed transform cannot consume a generic "
                        f"derived receipt: {input_id}"
                    )
                inputs.append(receipt)
            normalized_claim = dict(claim_payload)
            claim_payload_sha256 = content_sha256(normalized_claim)
            source_span = (
                f"derived:{purpose}:{required_text(algorithm_version, 'algorithm_version')}"
            )
            source_content_sha256 = content_sha256(
                tuple(
                    sorted(
                        str(item.receipt_sha256)
                        for item in inputs
                    )
                )
            )
            claim_sha256 = content_sha256(
                {
                    "claim_payload_sha256": claim_payload_sha256,
                    "source_span": source_span,
                    "source_content_sha256": source_content_sha256,
                }
            )
            stable_id = receipt_id or (
                "paper-authority-"
                + content_sha256(
                    {
                        "issuer_id": self.issuer_id,
                        "dossier_id": dossier_id,
                        "purpose": purpose,
                        "subject_id": subject_id,
                        "object_id": object_id,
                        "predicate": predicate,
                        "inputs": normalized_input_ids,
                        "claim_payload_sha256": claim_payload_sha256,
                    }
                )[:32]
            )
            issued_at = max(item.issued_at for item in inputs)
            body = {
                "id": stable_id,
                "receipt_type": receipt_type,
                "transform_id": transform_id,
                "issuer_id": self.issuer_id,
                "issued_at": issued_at,
                "dossier_id": dossier_id,
                "privacy_scope": privacy_scope,
                "kind": required_text(kind, "kind"),
                "authorized": authorized,
                "authorization_scope": (
                    purpose if authorized else "generic_derived"
                ),
                "purpose": purpose,
                "subject_id": required_text(subject_id, "subject_id"),
                "object_id": required_text(object_id, "object_id"),
                "predicate": required_text(predicate, "predicate"),
                "source_span": source_span,
                "extraction_id": None,
                "source_evidence_id": None,
                "source_document_id": None,
                "document_chunk_id": None,
                "source_content_sha256": source_content_sha256,
                "input_receipt_ids": normalized_input_ids,
                "claim_payload": normalized_claim,
                "claim_payload_sha256": claim_payload_sha256,
                "claim_sha256": claim_sha256,
                "canonical_source_id": None,
                "canonical_work_id": None,
                "direction_policy": None,
            }
            return self._store_receipt(
                executor,
                self._signed_evidence(body),
            )

    def _issue_governed_transform_receipt(
        self,
        *,
        transform_id: str,
        purpose: AuthorityPurpose,
        dossier_id: str,
        privacy_scope: str,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        input_receipt_ids: Sequence[str],
        claim_payload: Mapping[str, Any],
        algorithm_version: str,
        receipt_id: str | None = None,
    ) -> EvidenceReceipt:
        return self._issue_input_receipt(
            receipt_type="governed_transform",
            transform_id=required_text(transform_id, "transform_id"),
            authorized=True,
            purpose=purpose,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            input_receipt_ids=input_receipt_ids,
            claim_payload=claim_payload,
            algorithm_version=algorithm_version,
            receipt_id=receipt_id,
        )

    def _receipts_from_executor(
        self,
        executor: Any,
        receipt_ids: Sequence[str],
    ) -> tuple[EvidenceReceipt, ...]:
        receipts: list[EvidenceReceipt] = []
        for receipt_id in receipt_ids:
            receipt = self._receipt_from_executor(executor, receipt_id)
            if receipt is None:
                raise EvidenceAuthorityIntegrityError(
                    f"missing input authority receipt: {receipt_id}"
                )
            receipts.append(receipt)
        return tuple(receipts)

    def _replay_method_anatomy_receipt(
        self,
        executor: Any,
        receipt: EvidenceReceipt,
        *,
        dossier_id: str,
        privacy_scope: str,
        paper_id: str,
    ) -> dict[str, object]:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        if (
            receipt.authorized is not True
            or receipt.authorization_scope != "method_anatomy"
            or receipt.receipt_type != "governed_transform"
            or receipt.transform_id != PAPER_METHOD_ANATOMY_TRANSFORM_ID
            or receipt.kind != "method_anatomy_computation"
            or receipt.purpose != "method_anatomy"
            or receipt.dossier_id != dossier_id
            or receipt.privacy_scope != normalized_scope
            or receipt.subject_id != paper_id
            or receipt.object_id != paper_id
            or receipt.predicate != "method_anatomy"
            or receipt.source_span
            != (
                "derived:method_anatomy:"
                + PAPER_METHOD_ANATOMY_ALGORITHM_VERSION
            )
        ):
            raise EvidenceAuthorityIntegrityError(
                "method anatomy requires its dedicated governed transform"
            )
        sources = self._receipts_from_executor(
            executor,
            receipt.input_receipt_ids,
        )
        if any(
            not is_exact_method_source_receipt(
                source,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                paper_id=paper_id,
            )
            for source in sources
        ):
            raise EvidenceAuthorityIntegrityError(
                "method anatomy requires exact replayed method source receipts"
            )
        expected = method_anatomy_claim_payload(
            paper_id=paper_id,
            dossier_id=dossier_id,
            privacy_scope=normalized_scope,
            source_receipts=sources,
        )
        if (
            tuple(receipt.input_receipt_ids)
            != tuple(expected["evidence_ids"])
            or dict(receipt.claim_payload) != expected
            or receipt.claim_payload_sha256 != content_sha256(expected)
        ):
            raise EvidenceAuthorityIntegrityError(
                "method anatomy governed transform did not replay"
            )
        return expected

    def verify_method_anatomy_receipt(
        self,
        receipt_id: str,
        *,
        dossier_id: str,
        privacy_scope: str,
        paper_id: str,
        executor: Any | None = None,
    ) -> EvidenceReceipt:
        if executor is None:
            with self._read_transaction() as owned_executor:
                self._verify_repository_namespace(owned_executor)
                receipt = self._receipt_from_executor(
                    owned_executor,
                    receipt_id,
                )
                if receipt is None:
                    raise EvidenceAuthorityIntegrityError(
                        "method anatomy authority receipt is missing"
                    )
                self._replay_method_anatomy_receipt(
                    owned_executor,
                    receipt,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    paper_id=paper_id,
                )
                return receipt
        self.verify_repository_executor(executor)
        receipt = self._receipt_from_executor(executor, receipt_id)
        if receipt is None:
            raise EvidenceAuthorityIntegrityError(
                "method anatomy authority receipt is missing"
            )
        self._replay_method_anatomy_receipt(
            executor,
            receipt,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            paper_id=paper_id,
        )
        return receipt

    @staticmethod
    def _replay_relation_score_from_claim(
        claim: Mapping[str, Any],
    ) -> float:
        relation = str(claim.get("relation") or "")
        inputs = dict(claim.get("inputs") or {})
        if relation in {
            "benchmark_overlap",
            "bibliographic_coupling",
            "co_citation",
            "dataset_overlap",
            "method_component_overlap",
            "same_lab",
            "shared_author",
        }:
            numerator = float(
                inputs.get(
                    "intersection_count",
                    inputs.get("shared_citing_count", 0),
                )
            )
            denominator = float(
                inputs.get(
                    "union_count",
                    inputs.get("citing_union_count", 0),
                )
            )
            if denominator <= 0:
                raise EvidenceAuthorityIntegrityError(
                    "novelty relation has an invalid denominator"
                )
            return numerator / denominator
        if relation == "benchmark_disagreement":
            focal = float(inputs["normalized_focal_value"])
            target = float(inputs["normalized_target_value"])
            difference = abs(focal - target)
            if (
                abs(
                    difference
                    - float(inputs["normalized_absolute_difference"])
                )
                > 1e-12
            ):
                raise EvidenceAuthorityIntegrityError(
                    "novelty relation benchmark difference does not replay"
                )
            return min(1.0, difference)
        if relation == "semantic_neighbor":
            return float(inputs["similarity"])
        return float(claim["score"])

    def _verify_novelty_relation_receipt(
        self,
        executor: Any,
        receipt: EvidenceReceipt,
        *,
        dossier_id: str,
        privacy_scope: str,
        focal_paper_id: str,
        comparison_paper_id: str,
    ) -> None:
        endpoints = {focal_paper_id, comparison_paper_id}
        if (
            receipt.authorized is not True
            or receipt.dossier_id != dossier_id
            or not privacy_allows(
                receipt.privacy_scope,
                privacy_scope,
            )
            or receipt.purpose != "relation"
            or {receipt.subject_id, receipt.object_id} != endpoints
        ):
            raise EvidenceAuthorityIntegrityError(
                "novelty requires an exact comparison relation"
            )
        if receipt.receipt_type == "source":
            payload = dict(receipt.claim_payload)
            try:
                relation_source_payload_sha256(payload)
                canonical = relation_pair_assertion_payload(
                    subject_id=payload.get("subject_id"),
                    object_id=payload.get("object_id"),
                    predicate=payload.get("predicate"),
                    observation=payload.get("observation"),
                )
            except (TypeError, ValueError) as exc:
                raise EvidenceAuthorityIntegrityError(
                    "novelty comparison relation source is invalid"
                ) from exc
            if (
                receipt.extraction_id is None
                or receipt.transform_id
                != PAPER_RELATION_SOURCE_TRANSFORM_ID
                or receipt.authorization_scope != "relation"
                or payload != canonical
                or {
                    canonical["subject_id"],
                    canonical["object_id"],
                }
                != endpoints
                or receipt.predicate != canonical["predicate"]
            ):
                raise EvidenceAuthorityIntegrityError(
                    "novelty comparison relation source is invalid"
                )
            return
        claim = dict(receipt.claim_payload)
        required_fields = {
            "source_id",
            "target_id",
            "relation",
            "claim_type",
            "status",
            "score",
            "confidence",
            "evidence_ids",
            "discovery_method",
            "algorithm_version",
            "inputs",
            "inputs_sha256",
            "source_node_type",
            "target_node_type",
            "blockers",
        }
        if (
            receipt.receipt_type != "governed_transform"
            or receipt.transform_id != "paper-relation-computation.v1"
            or receipt.kind != "relation_computation"
            or receipt.authorization_scope != "relation"
            or set(claim) != required_fields
            or {
                str(claim.get("source_id") or ""),
                str(claim.get("target_id") or ""),
            }
            != endpoints
            or claim.get("relation") != receipt.predicate
            or claim.get("claim_type") != "computed_relation"
            or claim.get("status") != "accepted"
            or claim.get("blockers") not in ([], ())
            or tuple(
                sorted(str(item) for item in claim.get("evidence_ids", ()))
            )
            != tuple(receipt.input_receipt_ids)
            or content_sha256(dict(claim.get("inputs") or {}))
            != claim.get("inputs_sha256")
            or receipt.source_span
            != (
                "derived:relation:"
                + str(claim.get("algorithm_version") or "")
            )
        ):
            raise EvidenceAuthorityIntegrityError(
                "novelty comparison relation transform is invalid"
            )
        source_inputs = self._receipts_from_executor(
            executor,
            receipt.input_receipt_ids,
        )
        endpoint_coverage: set[str] = set()
        for source in source_inputs:
            payload = dict(source.claim_payload)
            try:
                canonical = relation_endpoint_input_payload(
                    paper_id=payload.get("paper_id"),
                    predicate=payload.get("predicate"),
                    feature=payload.get("feature"),
                    values=payload.get("values"),
                )
            except (TypeError, ValueError) as exc:
                raise EvidenceAuthorityIntegrityError(
                    "novelty comparison relation input is invalid"
                ) from exc
            paper_id = canonical["paper_id"]
            if (
                source.authorized is not True
                or source.authorization_scope != "relation"
                or source.receipt_type != "source"
                or source.transform_id
                != PAPER_RELATION_SOURCE_TRANSFORM_ID
                or source.extraction_id is None
                or source.purpose != "relation"
                or source.dossier_id != dossier_id
                or not privacy_allows(
                    source.privacy_scope,
                    privacy_scope,
                )
                or payload != canonical
                or paper_id not in endpoints
                or source.subject_id != paper_id
                or source.object_id != paper_id
                or source.predicate != receipt.predicate
            ):
                raise EvidenceAuthorityIntegrityError(
                    "novelty comparison relation input is invalid"
                )
            endpoint_coverage.add(paper_id)
        try:
            replayed_score = self._replay_relation_score_from_claim(
                claim
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise EvidenceAuthorityIntegrityError(
                "novelty comparison relation score is invalid"
            ) from exc
        if (
            endpoint_coverage != endpoints
            or abs(float(claim["score"]) - replayed_score) > 1e-12
            or abs(float(claim["confidence"]) - replayed_score) > 1e-12
        ):
            raise EvidenceAuthorityIntegrityError(
                "novelty comparison relation did not replay"
            )

    def _novelty_claim_from_executor(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
        focal_paper_id: str,
        comparison_paper_id: str,
        component_type: str,
        input_receipt_ids: Sequence[str],
    ) -> tuple[dict[str, object], bool]:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        inputs = self._receipts_from_executor(
            executor,
            normalized_input_ids,
        )
        anatomy_by_paper: dict[
            str,
            tuple[EvidenceReceipt, dict[str, object]],
        ] = {}
        relation_receipts: list[EvidenceReceipt] = []
        for receipt in inputs:
            if (
                receipt.purpose == "method_anatomy"
                and receipt.receipt_type == "governed_transform"
                and receipt.transform_id
                == PAPER_METHOD_ANATOMY_TRANSFORM_ID
                and receipt.subject_id
                in {focal_paper_id, comparison_paper_id}
            ):
                claim = self._replay_method_anatomy_receipt(
                    executor,
                    receipt,
                    dossier_id=dossier_id,
                    privacy_scope=normalized_scope,
                    paper_id=receipt.subject_id,
                )
                if receipt.subject_id in anatomy_by_paper:
                    raise EvidenceAuthorityIntegrityError(
                        "novelty has duplicate method anatomy inputs"
                    )
                anatomy_by_paper[receipt.subject_id] = (
                    receipt,
                    claim,
                )
            elif (
                receipt.purpose == "relation"
                and {
                    receipt.subject_id,
                    receipt.object_id,
                }
                == {focal_paper_id, comparison_paper_id}
            ):
                relation_receipts.append(receipt)
        if set(anatomy_by_paper) != {
            focal_paper_id,
            comparison_paper_id,
        }:
            raise EvidenceAuthorityIntegrityError(
                "novelty requires exact focal and comparison method anatomy"
            )
        if len(relation_receipts) != 1:
            raise EvidenceAuthorityIntegrityError(
                "novelty requires exactly one comparison relation"
            )
        relation_receipt = relation_receipts[0]
        self._verify_novelty_relation_receipt(
            executor,
            relation_receipt,
            dossier_id=dossier_id,
            privacy_scope=normalized_scope,
            focal_paper_id=focal_paper_id,
            comparison_paper_id=comparison_paper_id,
        )

        try:
            history = self._load_identity_history(
                executor,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
            )
            identities = self._load_identities(
                executor,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                history=history,
            )
            self._load_redirects(
                executor,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                identities=identities,
                history=history,
            )
        except IdentityAuthorityIntegrityError as exc:
            raise EvidenceAuthorityIntegrityError(
                "novelty canonical identity inputs are invalid"
            ) from exc
        identity_source_ids: set[str] = set()
        for paper_id in (focal_paper_id, comparison_paper_id):
            identity = identities.get(paper_id)
            if identity is None:
                raise EvidenceAuthorityIntegrityError(
                    f"novelty canonical identity is missing: {paper_id}"
                )
            for evidence_id in identity.evidence_ids:
                source = next(
                    (
                        item
                        for item in inputs
                        if item.id == evidence_id
                    ),
                    None,
                )
                if (
                    source is None
                    or source.authorized is not True
                    or source.authorization_scope != "identity"
                    or source.receipt_type != "source"
                    or source.transform_id
                    != PAPER_IDENTITY_SOURCE_TRANSFORM_ID
                    or source.extraction_id is None
                    or source.purpose != "identity"
                    or source.dossier_id != dossier_id
                    or not privacy_allows(
                        source.privacy_scope,
                        normalized_scope,
                    )
                    or source.claim_payload_sha256
                    not in identity.evidence_claim_sha256s
                ):
                    raise EvidenceAuthorityIntegrityError(
                        "novelty canonical identity source did not replay"
                    )
                identity_source_ids.add(source.id)

        focal_anatomy_receipt, focal_anatomy = anatomy_by_paper[
            focal_paper_id
        ]
        comparison_anatomy_receipt, comparison_anatomy = (
            anatomy_by_paper[comparison_paper_id]
        )
        focal_components = {
            str(item["component_type"]): dict(item)
            for item in focal_anatomy["components"]
        }
        comparison_components = {
            str(item["component_type"]): dict(item)
            for item in comparison_anatomy["components"]
        }
        if component_type not in set(focal_components).union(
            comparison_components
        ):
            raise EvidenceAuthorityIntegrityError(
                "novelty component is absent from both method anatomies"
            )
        focal_component = focal_components.get(component_type)
        comparison_component = comparison_components.get(component_type)
        blockers: list[str] = []
        if focal_component is None:
            delta_type = "unproven"
            blockers.append("missing_focal_extraction")
        elif comparison_component is None:
            delta_type = "unproven"
            blockers.append("missing_comparison_extraction")
        else:
            combined = set(
                _ordered_texts(
                    dict(focal_component["annotations"]).get(
                        "combines_components"
                    )
                )
            )
            comparison_parts = set(
                _ordered_texts(
                    dict(comparison_component["annotations"]).get(
                        "component_parts"
                    )
                )
            )
            if len(combined) >= 2 and not comparison_parts:
                comparison_text = set(
                    _normalized_method_text(
                        comparison_component["text"]
                    ).split()
                )
                comparison_parts = {
                    part
                    for part in combined
                    if _normalized_method_text(part)
                    in comparison_text
                }
            delta_type = (
                "combined"
                if len(combined) >= 2
                and combined.issubset(comparison_parts)
                else "modified"
            )
        hypothesis = delta_type == "unproven"
        basis = (
            "model_inferred"
            if hypothesis
            else (
                "author_stated"
                if focal_component is not None
                and dict(focal_component["annotations"]).get(
                    "author_claim"
                )
                else "deterministically_computed"
            )
        )
        if (
            hypothesis
            and focal_component is not None
            and comparison_component is None
        ):
            explanation = (
                f"The focal paper has an evidence-backed {component_type} "
                f"component, but absence from {comparison_paper_id} "
                "is unproven."
            )
        elif (
            hypothesis
            and focal_component is None
            and comparison_component is not None
        ):
            explanation = (
                f"{comparison_paper_id} has an evidence-backed "
                f"{component_type} component, but absence from the focal "
                "paper is unproven."
            )
        elif delta_type == "combined":
            explanation = (
                "The focal paper composes multiple evidence-backed "
                f"{component_type} parts that remain separate in "
                f"{comparison_paper_id}."
            )
        else:
            explanation = (
                f"The evidence-backed {component_type} implementation "
                f"differs from {comparison_paper_id}."
            )
        focal_chunk_ids = tuple(
            focal_component["chunk_ids"]
            if focal_component is not None
            else ()
        )
        comparison_chunk_ids = tuple(
            comparison_component["chunk_ids"]
            if comparison_component is not None
            else ()
        )
        component_source_ids = set(
            focal_component["evidence_ids"]
            if focal_component is not None
            else ()
        ) | set(
            comparison_component["evidence_ids"]
            if comparison_component is not None
            else ()
        )
        expected_input_ids = tuple(
            sorted(
                component_source_ids
                | identity_source_ids
                | {
                    focal_anatomy_receipt.id,
                    comparison_anatomy_receipt.id,
                    relation_receipt.id,
                }
            )
        )
        if normalized_input_ids != expected_input_ids:
            raise EvidenceAuthorityIntegrityError(
                "novelty inputs do not match canonical identity, method, "
                "relation, and source inputs"
            )
        claim = {
            "delta_id": (
                "novelty-delta-"
                + content_sha256(
                    [
                        focal_paper_id,
                        comparison_paper_id,
                        component_type,
                        delta_type,
                        focal_chunk_ids,
                        comparison_chunk_ids,
                    ]
                )[:20]
            ),
            "focal_paper_id": focal_paper_id,
            "comparison_paper_id": comparison_paper_id,
            "component_type": component_type,
            "delta_type": delta_type,
            "basis": basis,
            "explanation": explanation,
            "focal_chunk_ids": list(focal_chunk_ids),
            "comparison_chunk_ids": list(comparison_chunk_ids),
            "evidence_ids": list(expected_input_ids),
            "confidence": (
                0.49
                if hypothesis
                else (0.9 if basis == "author_stated" else 0.8)
            ),
            "blockers": sorted(set(blockers)),
        }
        return claim, hypothesis

    def verify_novelty_receipt(
        self,
        receipt: EvidenceReceipt,
        *,
        expected_claim: Mapping[str, Any],
        executor: Any,
    ) -> EvidenceReceipt:
        self.verify_repository_executor(executor)
        claim = dict(receipt.claim_payload)
        replayed, hypothesis = self._novelty_claim_from_executor(
            executor,
            dossier_id=receipt.dossier_id,
            privacy_scope=receipt.privacy_scope,
            focal_paper_id=receipt.subject_id,
            comparison_paper_id=receipt.object_id,
            component_type=str(claim.get("component_type") or ""),
            input_receipt_ids=receipt.input_receipt_ids,
        )
        expected_kind = (
            "unproven_novelty_hypothesis"
            if hypothesis
            else "novelty_computation"
        )
        if (
            receipt.authorized is not True
            or receipt.authorization_scope != "novelty"
            or receipt.receipt_type != "governed_transform"
            or receipt.transform_id != PAPER_NOVELTY_TRANSFORM_ID
            or receipt.kind != expected_kind
            or receipt.purpose != "novelty"
            or receipt.predicate != "novelty_delta"
            or receipt.source_span
            != "derived:novelty:" + PAPER_NOVELTY_ALGORITHM_VERSION
            or claim != replayed
            or claim != dict(expected_claim)
            or receipt.claim_payload_sha256 != content_sha256(replayed)
        ):
            raise EvidenceAuthorityIntegrityError(
                "novelty authority receipt must be an authorized governed "
                "transform with deterministic replay"
            )
        return receipt

    def issue_relation_computation_receipt(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        input_receipt_ids: Sequence[str],
        claim_payload: Mapping[str, Any],
        algorithm_version: str,
    ) -> EvidenceReceipt:
        normalized_claim = dict(claim_payload)
        required_fields = {
            "source_id",
            "target_id",
            "relation",
            "claim_type",
            "status",
            "score",
            "confidence",
            "evidence_ids",
            "discovery_method",
            "algorithm_version",
            "inputs",
            "inputs_sha256",
            "source_node_type",
            "target_node_type",
            "blockers",
        }
        if (
            set(normalized_claim) != required_fields
            or normalized_claim.get("source_id") != subject_id
            or normalized_claim.get("target_id") != object_id
            or normalized_claim.get("relation") != predicate
            or normalized_claim.get("claim_type") != "computed_relation"
            or normalized_claim.get("status") != "accepted"
            or normalized_claim.get("blockers") not in ([], ())
            or normalized_claim.get("algorithm_version")
            != algorithm_version
            or tuple(
                sorted(
                    str(item)
                    for item in normalized_claim.get(
                        "evidence_ids",
                        (),
                    )
                )
            )
            != tuple(sorted(set(input_receipt_ids)))
            or content_sha256(
                dict(normalized_claim.get("inputs") or {})
            )
            != normalized_claim.get("inputs_sha256")
        ):
            raise EvidenceAuthorityIntegrityError(
                "relation computation transform contract mismatch"
            )
        normalized_input_ids = tuple(sorted(set(input_receipt_ids)))
        endpoint_coverage: set[str] = set()
        with self._read_transaction() as executor:
            self._verify_repository_namespace(executor)
            for input_id in normalized_input_ids:
                receipt = self._receipt_from_executor(executor, input_id)
                if receipt is None:
                    raise EvidenceAuthorityIntegrityError(
                        "relation computation endpoint source payload "
                        f"is missing: {input_id}"
                    )
                payload = dict(receipt.claim_payload)
                try:
                    canonical_endpoint = relation_endpoint_input_payload(
                        paper_id=payload.get("paper_id"),
                        predicate=payload.get("predicate"),
                        feature=payload.get("feature"),
                        values=payload.get("values"),
                    )
                except (TypeError, ValueError) as exc:
                    raise EvidenceAuthorityIntegrityError(
                        "relation computation requires exact endpoint "
                        "source payloads"
                    ) from exc
                paper_id = canonical_endpoint["paper_id"]
                if (
                    payload.get("schema")
                    != "paper-relation-endpoint-input.v1"
                    or canonical_endpoint != payload
                    or receipt.receipt_type != "source"
                    or receipt.extraction_id is None
                    or receipt.purpose != "relation"
                    or receipt.dossier_id != dossier_id
                    or not privacy_allows(
                        receipt.privacy_scope,
                        privacy_scope,
                    )
                    or paper_id not in {subject_id, object_id}
                    or canonical_endpoint["predicate"] != predicate
                    or receipt.subject_id != paper_id
                    or receipt.object_id != paper_id
                    or receipt.predicate != predicate
                ):
                    raise EvidenceAuthorityIntegrityError(
                        "relation computation requires exact endpoint "
                        "source payloads"
                    )
                endpoint_coverage.add(paper_id)
        if endpoint_coverage != {subject_id, object_id}:
            raise EvidenceAuthorityIntegrityError(
                "relation computation requires exact endpoint source payloads"
            )
        return self._issue_governed_transform_receipt(
            transform_id="paper-relation-computation.v1",
            purpose="relation",
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            kind="relation_computation",
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            input_receipt_ids=input_receipt_ids,
            claim_payload=normalized_claim,
            algorithm_version=algorithm_version,
        )

    def issue_method_anatomy_receipt(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
        paper_id: str,
        input_receipt_ids: Sequence[str],
    ) -> EvidenceReceipt:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        with self._read_transaction() as executor:
            self._verify_repository_namespace(executor)
            sources = self._receipts_from_executor(
                executor,
                normalized_input_ids,
            )
            if any(
                not is_exact_method_source_receipt(
                    source,
                    dossier_id=dossier_id,
                    privacy_scope=normalized_scope,
                    paper_id=paper_id,
                )
                for source in sources
            ):
                raise EvidenceAuthorityIntegrityError(
                    "method anatomy requires exact replayed method source "
                    "receipts"
                )
            claim = method_anatomy_claim_payload(
                paper_id=paper_id,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                source_receipts=sources,
            )
        return self._issue_governed_transform_receipt(
            transform_id=PAPER_METHOD_ANATOMY_TRANSFORM_ID,
            purpose="method_anatomy",
            dossier_id=dossier_id,
            privacy_scope=normalized_scope,
            kind="method_anatomy_computation",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="method_anatomy",
            input_receipt_ids=normalized_input_ids,
            claim_payload=claim,
            algorithm_version=PAPER_METHOD_ANATOMY_ALGORITHM_VERSION,
        )

    def issue_novelty_receipt(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
        focal_paper_id: str,
        comparison_paper_id: str,
        component_type: str,
        input_receipt_ids: Sequence[str],
    ) -> EvidenceReceipt:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        with self._read_transaction() as executor:
            self._verify_repository_namespace(executor)
            claim, hypothesis = self._novelty_claim_from_executor(
                executor,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                focal_paper_id=focal_paper_id,
                comparison_paper_id=comparison_paper_id,
                component_type=required_text(
                    component_type,
                    "component_type",
                ),
                input_receipt_ids=normalized_input_ids,
            )
        return self._issue_governed_transform_receipt(
            transform_id=PAPER_NOVELTY_TRANSFORM_ID,
            purpose="novelty",
            dossier_id=dossier_id,
            privacy_scope=normalized_scope,
            kind=(
                "unproven_novelty_hypothesis"
                if hypothesis
                else "novelty_computation"
            ),
            subject_id=focal_paper_id,
            object_id=comparison_paper_id,
            predicate="novelty_delta",
            input_receipt_ids=normalized_input_ids,
            claim_payload=claim,
            algorithm_version=PAPER_NOVELTY_ALGORITHM_VERSION,
        )

    def issue_opportunity_receipt(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
        opportunity_id: str,
        source_kind: str,
        input_receipt_ids: Sequence[str],
        generated_design: Mapping[str, Any],
        provenance: Mapping[str, Any],
    ) -> EvidenceReceipt:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        normalized_opportunity_id = required_text(
            opportunity_id,
            "opportunity_id",
        )
        normalized_source_kind = required_text(
            source_kind,
            "source_kind",
        )
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        source_receipts = tuple(
            self.get_receipt(receipt_id)
            for receipt_id in normalized_input_ids
        )
        if any(
            receipt is None
            or not is_exact_opportunity_source_receipt(
                receipt,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                source_kind=normalized_source_kind,
                opportunity_id=normalized_opportunity_id,
            )
            for receipt in source_receipts
        ):
            raise EvidenceAuthorityIntegrityError(
                "opportunity derivation requires exact replayed source "
                "observations"
            )
        from getinfo.paper_atlas.opportunities import (
            OpportunityAnalyzer,
            opportunity_derivation_claim_payload,
        )

        design = json.loads(canonical_json(dict(generated_design)))
        normalized_provenance = json.loads(
            canonical_json(dict(provenance))
        )
        claim = opportunity_derivation_claim_payload(
            algorithm_version=PAPER_OPPORTUNITY_ALGORITHM_VERSION,
            input_receipt_ids=normalized_input_ids,
            source_observation_sha256s=(
                str(receipt.claim_payload_sha256)
                for receipt in source_receipts
                if receipt is not None
            ),
            generated_design=design,
            provenance=normalized_provenance,
        )
        replayability = claim["replayability"]
        if replayability == "deterministic":
            try:
                expected_transform_input = (
                    self._opportunity_structural_input_from_receipts(
                        tuple(
                            receipt
                            for receipt in source_receipts
                            if receipt is not None
                        ),
                        dossier_id=dossier_id,
                        privacy_scope=normalized_scope,
                        opportunity_id=normalized_opportunity_id,
                        source_kind=normalized_source_kind,
                    )
                )
            except (TypeError, ValueError) as exc:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity deterministic derivation requires "
                    "source-bound structural input"
                ) from exc
            if normalized_provenance.get(
                "transform_input"
            ) != expected_transform_input:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity deterministic structural input does not "
                    "match its source observations"
                )
            try:
                replayed = OpportunityAnalyzer.replay_derivation(
                    normalized_provenance
                )
            except ValueError as exc:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity deterministic derivation did not replay"
                ) from exc
            if replayed != design:
                raise EvidenceAuthorityIntegrityError(
                    "opportunity deterministic derivation output mismatch"
                )
        elif replayability == "authenticated_not_executable":
            self.verify_model_invocation_provenance(
                normalized_provenance,
                generated_design=design,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                input_receipt_ids=normalized_input_ids,
            )
        else:
            raise EvidenceAuthorityIntegrityError(
                "opportunity derivation provenance is not authorized"
            )
        return self._issue_governed_transform_receipt(
            transform_id=PAPER_OPPORTUNITY_TRANSFORM_ID,
            purpose="opportunity",
            dossier_id=dossier_id,
            privacy_scope=normalized_scope,
            kind="opportunity_hypothesis",
            subject_id=normalized_opportunity_id,
            object_id=normalized_opportunity_id,
            predicate=normalized_source_kind,
            input_receipt_ids=normalized_input_ids,
            claim_payload=claim,
            algorithm_version=PAPER_OPPORTUNITY_ALGORITHM_VERSION,
        )

    @staticmethod
    def _opportunity_structural_input_from_receipts(
        source_receipts: Sequence[EvidenceReceipt],
        *,
        dossier_id: str,
        privacy_scope: str,
        opportunity_id: str,
        source_kind: str,
    ) -> dict[str, Any]:
        normalized_scope = normalize_privacy_scope(privacy_scope)
        if not source_receipts or any(
            not is_exact_opportunity_structural_source_receipt(
                receipt,
                dossier_id=dossier_id,
                privacy_scope=normalized_scope,
                source_kind=source_kind,
                opportunity_id=opportunity_id,
            )
            for receipt in source_receipts
        ):
            raise EvidenceAuthorityIntegrityError(
                "opportunity deterministic derivation requires exact "
                "structural source receipts"
            )
        structural_inputs = tuple(
            canonical_opportunity_structural_input(
                dict(receipt.claim_payload)["structural_input"]
            )
            for receipt in source_receipts
        )
        expected = structural_inputs[0]
        if any(item != expected for item in structural_inputs[1:]):
            raise EvidenceAuthorityIntegrityError(
                "opportunity structural source receipts conflict"
            )
        return {
            **expected,
            "evidence_ids": list(
                _ordered_texts(receipt.id for receipt in source_receipts)
            ),
        }

    def replay_opportunity_structural_input(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
        opportunity_id: str,
        source_kind: str,
        input_receipt_ids: Sequence[str],
        executor: Any | None = None,
    ) -> dict[str, Any]:
        normalized_input_ids = tuple(
            sorted(
                {
                    required_text(item, "input_receipt_id")
                    for item in input_receipt_ids
                }
            )
        )
        if executor is None:
            with self._read_transaction() as owned_executor:
                self._verify_repository_namespace(owned_executor)
                receipts = self._receipts_from_executor(
                    owned_executor,
                    normalized_input_ids,
                )
        else:
            self.verify_repository_executor(executor)
            receipts = self._receipts_from_executor(
                executor,
                normalized_input_ids,
            )
        return self._opportunity_structural_input_from_receipts(
            receipts,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            opportunity_id=opportunity_id,
            source_kind=source_kind,
        )

    def issue_derived_receipt(
        self,
        *,
        purpose: AuthorityPurpose,
        dossier_id: str,
        privacy_scope: str,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        input_receipt_ids: Sequence[str],
        claim_payload: Mapping[str, Any],
        algorithm_version: str,
        receipt_id: str | None = None,
    ) -> EvidenceReceipt:
        if (
            kind != "generic_derived"
            or algorithm_version != "paper-generic-derived.v1"
            or purpose in {"identity", "lineage", "relation"}
            or predicate == "authenticated_model_invocation"
        ):
            raise EvidenceAuthorityIntegrityError(
                "generic derived receipt cannot select factual kinds, "
                "authentication kinds, or caller-selected algorithms"
            )
        return self._issue_input_receipt(
            receipt_type="generic_derived",
            transform_id=None,
            authorized=False,
            purpose=purpose,
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            input_receipt_ids=input_receipt_ids,
            claim_payload=claim_payload,
            algorithm_version=algorithm_version,
            receipt_id=receipt_id,
        )

    def verify_receipt(
        self,
        receipt_id: str,
        *,
        dossier_id: str,
        privacy_scope: str,
        purpose: AuthorityPurpose,
        subject_id: str,
        object_id: str,
        predicate: str,
        claim_payload: Mapping[str, Any] | None = None,
    ) -> EvidenceReceipt:
        receipt = self.get_receipt(receipt_id)
        if receipt is None:
            raise EvidenceAuthorityIntegrityError(
                f"missing authority receipt: {receipt_id}"
            )
        expected = {
            "dossier_id": dossier_id,
            "privacy_scope": normalize_privacy_scope(privacy_scope),
            "purpose": purpose,
            "subject_id": subject_id,
            "object_id": object_id,
            "predicate": predicate,
        }
        actual = {
            "dossier_id": receipt.dossier_id,
            "privacy_scope": receipt.privacy_scope,
            "purpose": receipt.purpose,
            "subject_id": receipt.subject_id,
            "object_id": receipt.object_id,
            "predicate": receipt.predicate,
        }
        if actual != expected:
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt_id} binding mismatch"
            )
        if (
            claim_payload is not None
            and receipt.claim_payload_sha256 != content_sha256(dict(claim_payload))
        ):
            raise EvidenceAuthorityIntegrityError(
                f"authority receipt {receipt_id} claim mismatch"
            )
        return receipt


class SQLitePaperIdentityAuthority(RepositoryPaperAuthority):
    """Compatibility name for the unified migrated SQLite authority."""

    def __init__(
        self,
        database: str | Path | sqlite3.Connection,
        *,
        signing_key: bytes,
        issuer_id: str = "getinfo.paper_atlas.authority.v1",
    ) -> None:
        super().__init__(
            database,
            dialect="sqlite",
            issuer_id=issuer_id,
            signing_key=signing_key,
            apply_schema=True,
        )


def require_repository_paper_authority(
    value: object,
    *,
    allow_none: bool = False,
    verify_repository: bool = True,
) -> RepositoryPaperAuthority | None:
    """Accept only a trusted implementation with a live, instance-bound proof."""

    if value is None:
        if allow_none:
            return None
        raise TypeError("repository authority attestation is required")
    if type(value) not in {
        RepositoryPaperAuthority,
        SQLitePaperIdentityAuthority,
    }:
        raise TypeError(
            "repository authority attestation requires a trusted "
            "RepositoryPaperAuthority implementation"
        )
    authority = value
    try:
        attestation = (
            RepositoryPaperAuthority.repository_attestation.fget(
                authority
            )
            if verify_repository
            else authority._repository_attestation
        )
        if attestation is None:
            raise EvidenceAuthorityIntegrityError(
                "repository authority attestation is missing"
            )
        RepositoryPaperAuthority._verify_repository_attestation(
            authority,
            attestation,
        )
    except (AttributeError, EvidenceAuthorityIntegrityError, TypeError) as exc:
        raise TypeError("repository authority attestation is invalid") from exc
    return authority


__all__ = [
    "AuthorityPurpose",
    "PAPER_ATLAS_OPPORTUNITY_CAPABILITY_CONTRACT",
    "PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256",
    "PAPER_ATLAS_OPPORTUNITY_STAGE",
    "PAPER_METHOD_ANATOMY_ALGORITHM_VERSION",
    "PAPER_METHOD_ANATOMY_TRANSFORM_ID",
    "PAPER_METHOD_COMPONENT_TYPES",
    "PAPER_METHOD_SOURCE_TRANSFORM_ID",
    "PAPER_NOVELTY_ALGORITHM_VERSION",
    "PAPER_NOVELTY_TRANSFORM_ID",
    "PAPER_OPPORTUNITY_ALGORITHM_VERSION",
    "PAPER_OPPORTUNITY_SOURCE_KINDS",
    "PAPER_OPPORTUNITY_STRUCTURAL_SOURCE_SCHEMA",
    "PAPER_OPPORTUNITY_SOURCE_TRANSFORM_ID",
    "PAPER_OPPORTUNITY_TRANSFORM_ID",
    "RepositoryPaperAuthority",
    "SQLitePaperIdentityAuthority",
    "canonical_method_source_payload",
    "canonical_opportunity_source_payload",
    "canonical_opportunity_structural_input",
    "is_exact_method_source_receipt",
    "is_exact_opportunity_source_receipt",
    "is_exact_opportunity_structural_source_receipt",
    "method_anatomy_claim_payload",
    "require_repository_paper_authority",
]
