from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Protocol


INDEPENDENT_DERIVATION_KINDS = frozenset(
    {
        "author_original",
        "direct",
        "first_party",
        "original",
        "primary",
    }
)
INDEPENDENT_LIFECYCLE_STATUSES = frozenset(
    {
        "active",
        "probation",
        "canonical_verified",
        "high_trust_active",
        "specialist_active",
    }
)
SOURCE_IDENTITY_VOCAB_VERSION = "source-identity-v1"
SOURCE_ACTOR_KINDS = frozenset(
    {
        "company",
        "community",
        "conference",
        "government",
        "individual",
        "lab",
        "organization",
        "person",
        "project",
        "publisher",
        "research_lab",
        "university",
    }
)
SOURCE_PROVENANCE_KINDS = frozenset(
    {
        "code_release",
        "code_repository",
        "company_filing",
        "developer_observation",
        "experiment_result",
        "government_record",
        "lab_announcement",
        "market_data",
        "measured_experiment",
        "official",
        "official_document",
        "official_release",
        "paper",
        "peer_reviewed_paper",
        "people_movement",
        "policy_record",
        "policy_release",
        "primary_paper",
        "primary_research",
        "repository",
        "resource_allocation",
        "world_observation",
    }
)


class _RepositoryReader(Protocol):
    def _read_one(
        self,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None: ...


def _loads(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        decoded = json.loads(str(value or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _text(value: object) -> str:
    return str(value or "").strip()


def _first_text(*values: object) -> str:
    return next((_text(value) for value in values if _text(value)), "")


def _nested_source_id(raw: dict[str, Any]) -> str:
    candidates: list[object] = [
        raw.get("source_id"),
        raw.get("canonical_source_id"),
        raw.get("source_universe_id"),
    ]
    for key in (
        "source_universe",
        "provenance",
        "identity_verification",
        "capture_receipt",
    ):
        nested = raw.get(key)
        if isinstance(nested, dict):
            candidates.extend(
                (
                    nested.get("source_id"),
                    nested.get("canonical_source_id"),
                    nested.get("source_universe_id"),
                )
            )
    return _first_text(*candidates)


def _provenance_kind(source_type: str) -> str:
    normalized = source_type.strip().lower()
    if "paper" in normalized or "research" in normalized:
        return "primary_research"
    if "github" in normalized or "code" in normalized or "repository" in normalized:
        return "code_release"
    if "market" in normalized or "finance" in normalized:
        return "market_data"
    if "policy" in normalized or "government" in normalized:
        return "policy_record"
    return "official_release" if "official" in normalized else "world_observation"


@dataclass(frozen=True)
class CanonicalSourceIdentity:
    source_id: str
    identity_key: str
    actor_id: str
    actor_kind: str
    owner_id: str
    independence_group: str
    canonical_work_id: str
    provenance_kind: str
    derivation_kind: str
    lifecycle_status: str
    verified: bool
    independently_verified: bool
    identity_sha256: str
    vocabulary_version: str = SOURCE_IDENTITY_VOCAB_VERSION

    @property
    def vocabulary_valid(self) -> bool:
        return (
            self.vocabulary_version == SOURCE_IDENTITY_VOCAB_VERSION
            and self.actor_kind.strip().lower() in SOURCE_ACTOR_KINDS
            and self.provenance_kind.strip().lower()
            in SOURCE_PROVENANCE_KINDS
        )

    @property
    def counts_as_independent(self) -> bool:
        return (
            self.vocabulary_valid
            and
            self.lifecycle_status in INDEPENDENT_LIFECYCLE_STATUSES
            and self.verified
            and self.independently_verified
            and self.derivation_kind in INDEPENDENT_DERIVATION_KINDS
        )

    def as_snapshot_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "identity_key": self.identity_key,
            "actor_id": self.actor_id,
            "actor_kind": self.actor_kind,
            "owner_id": self.owner_id,
            "independence_group": self.independence_group,
            "canonical_work_id": self.canonical_work_id,
            "provenance_kind": self.provenance_kind,
            "derivation_kind": self.derivation_kind,
            "lifecycle_status": self.lifecycle_status,
            "verified": self.verified,
            "independently_verified": self.independently_verified,
            "counts_as_independent": self.counts_as_independent,
            "vocabulary_version": self.vocabulary_version,
            "vocabulary_valid": self.vocabulary_valid,
            "identity_sha256": self.identity_sha256,
        }


def load_canonical_source_identity(
    repository: _RepositoryReader,
    *,
    document_id: str,
) -> CanonicalSourceIdentity | None:
    document = repository._read_one(
        "SELECT raw_json FROM source_documents WHERE id=?",
        (document_id,),
    )
    if document is None:
        return None
    source_id = _nested_source_id(_loads(document.get("raw_json")))
    if not source_id:
        return None
    alias = repository._read_one(
        """
        SELECT canonical_source_id
        FROM source_identity_aliases_v2
        WHERE alias_source_id=?
        """,
        (source_id,),
    )
    canonical_source_id = _first_text(
        alias.get("canonical_source_id") if alias else "",
        source_id,
    )
    source = repository._read_one(
        """
        SELECT id, identity_key, source_type, lifecycle_status,
               parent_entity_id, raw_json
        FROM source_universe_sources
        WHERE id=?
        """,
        (canonical_source_id,),
    )
    if source is None:
        return None
    verification = repository._read_one(
        """
        SELECT MAX(verified) AS verified, MAX(independent) AS independent
        FROM source_identity_evidence
        WHERE source_id=? AND verified=1
        """,
        (canonical_source_id,),
    )
    raw = _loads(source.get("raw_json"))
    identity = raw.get("foresight_identity")
    if not isinstance(identity, dict):
        identity = raw.get("identity_verification")
    if not isinstance(identity, dict):
        identity = {}
    parent_entity_id = _text(source.get("parent_entity_id"))
    actor_id = _first_text(identity.get("actor_id"), parent_entity_id, canonical_source_id)
    owner_id = _first_text(identity.get("owner_id"), parent_entity_id, actor_id)
    canonical_work_id = _first_text(
        identity.get("canonical_work_id"),
        identity.get("upstream_work_id"),
        source.get("identity_key"),
    )
    identity_fields = {
        "source_id": canonical_source_id,
        "identity_key": _text(source.get("identity_key")),
        "actor_id": actor_id,
        "actor_kind": _first_text(
            identity.get("actor_kind"),
            "organization",
        ).lower(),
        "owner_id": owner_id,
        "independence_group": _first_text(
            identity.get("independence_group"),
            f"owner:{owner_id}",
        ),
        "canonical_work_id": canonical_work_id,
        "provenance_kind": _first_text(
            identity.get("provenance_kind"),
            _provenance_kind(_text(source.get("source_type"))),
        ).lower(),
        "derivation_kind": _first_text(
            identity.get("derivation_kind"),
            "original",
        ).lower(),
        "lifecycle_status": _text(source.get("lifecycle_status")).lower(),
        "verified": bool((verification or {}).get("verified")),
        "independently_verified": bool((verification or {}).get("independent")),
        "vocabulary_version": SOURCE_IDENTITY_VOCAB_VERSION,
    }
    identity_sha256 = hashlib.sha256(
        json.dumps(
            {
                "schema": "dossier.canonical_source_identity.v1",
                **identity_fields,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return CanonicalSourceIdentity(  # type: ignore[arg-type]
        **(identity_fields | {"identity_sha256": identity_sha256})
    )


__all__ = [
    "CanonicalSourceIdentity",
    "INDEPENDENT_DERIVATION_KINDS",
    "INDEPENDENT_LIFECYCLE_STATUSES",
    "SOURCE_ACTOR_KINDS",
    "SOURCE_IDENTITY_VOCAB_VERSION",
    "SOURCE_PROVENANCE_KINDS",
    "load_canonical_source_identity",
]
