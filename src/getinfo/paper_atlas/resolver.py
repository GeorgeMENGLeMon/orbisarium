from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

from getinfo.paper_atlas.authority import (
    RepositoryPaperAuthority,
    SQLitePaperIdentityAuthority,
    require_repository_paper_authority,
)
from getinfo.paper_atlas.authority_models import (
    IdentityAuthorityConflict,
    IdentityAuthorityDecision,
    IdentityAuthorityIntegrityError,
    IdentityAuthorityReceipt,
    IdentityComponentClaim,
    IdentityRecordClaim,
    IdentityRedirectReceipt,
    PaperIdentityAuthorityPort,
)
from getinfo.paper_atlas.integrity import (
    EvidenceAuthorityPort,
    content_sha256,
    normalize_external_identifier,
    normalize_privacy_scope,
    ordered_strings,
    receipt_blockers,
    required_text,
)


_HARD_ID_KINDS = ("doi", "arxiv", "openreview", "openalex")


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _normalized_title(value: object) -> str:
    normalized = unicodedata.normalize(
        "NFKC",
        required_text(value, "title"),
    ).casefold()
    normalized = re.sub(r"[\W_]+", " ", normalized, flags=re.UNICODE)
    return " ".join(normalized.split())


def _normalized_author(value: object) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
    normalized = re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE)
    return " ".join(normalized.split())


class PaperSourceRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    record_id: str
    source: str
    title: str
    authors: tuple[str, ...]
    publication_date: str
    external_ids: tuple[tuple[str, str], ...]
    arxiv_version: str | None = None
    evidence_ids: tuple[str, ...]
    dossier_id: str
    privacy_scope: str

    @computed_field
    @property
    def normalized_title(self) -> str:
        return _normalized_title(self.title)

    @computed_field
    @property
    def normalized_authors(self) -> tuple[str, ...]:
        return tuple(sorted(_normalized_author(item) for item in self.authors))

    @computed_field
    @property
    def publication_year(self) -> int:
        return date.fromisoformat(self.publication_date).year


def _parse_paper_source_record(raw: Mapping[str, Any]) -> PaperSourceRecord:
    external_ids: list[tuple[str, str]] = []
    arxiv_version: str | None = None
    supplied_ids = raw.get("external_ids")
    if not isinstance(supplied_ids, Mapping):
        supplied_ids = {}
    for raw_kind, raw_value in sorted(supplied_ids.items()):
        kind = str(raw_kind).strip().casefold()
        value, version = normalize_external_identifier(kind, raw_value)
        external_ids.append((kind, value))
        if kind == "arxiv" and version:
            arxiv_version = version
    publication_date = date.fromisoformat(
        required_text(raw.get("publication_date"), "publication_date")
    ).isoformat()
    authors = ordered_strings(raw.get("authors"))
    if not authors:
        raise ValueError("authors are required")
    return PaperSourceRecord(
        record_id=required_text(raw.get("record_id"), "record_id"),
        source=required_text(raw.get("source"), "source"),
        title=required_text(raw.get("title"), "title"),
        authors=authors,
        publication_date=publication_date,
        external_ids=tuple(external_ids),
        arxiv_version=arxiv_version,
        evidence_ids=ordered_strings(raw.get("evidence_ids")),
        dossier_id=required_text(raw.get("dossier_id"), "dossier_id"),
        privacy_scope=normalize_privacy_scope(raw.get("privacy_scope")),
    )


def _paper_identity_claim_payload(
    record: PaperSourceRecord,
) -> dict[str, object]:
    return {
        "record_id": record.record_id,
        "source": record.source,
        "title": record.normalized_title,
        "authors": record.normalized_authors,
        "publication_date": record.publication_date,
        "external_ids": record.external_ids,
        "arxiv_version": record.arxiv_version,
        "dossier_id": record.dossier_id,
        "privacy_scope": record.privacy_scope,
    }


def paper_identity_claim_sha256(raw: Mapping[str, Any]) -> str:
    """Hash every normalized factual field authorized by an identity receipt."""

    return content_sha256(paper_identity_claim_payload(raw))


def paper_identity_claim_payload(
    raw: Mapping[str, Any],
) -> dict[str, object]:
    """Return the exact normalized payload a repository receipt must bind."""

    return _paper_identity_claim_payload(_parse_paper_source_record(raw))


class CanonicalPaperIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    paper_id: str
    external_ids: tuple[tuple[str, str], ...]
    title: str
    title_aliases: tuple[str, ...]
    authors: tuple[str, ...]
    publication_dates: tuple[str, ...]
    version_history: tuple[str, ...]
    source_record_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    unresolved_conflicts: tuple[str, ...]
    privacy_scope: str
    identity_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class PaperAliasCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    record_ids: tuple[str, str]
    status: str = "candidate"
    similarity: float = Field(ge=0.0, le=1.0)
    reasons: tuple[str, ...]
    required_evidence: tuple[str, ...]


class UnresolvedPaperRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    record_id: str
    reasons: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class PaperIdentityResolution(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    canonical_papers: tuple[CanonicalPaperIdentity, ...]
    alias_candidates: tuple[PaperAliasCandidate, ...]
    unresolved_records: tuple[UnresolvedPaperRecord, ...]
    identity_redirects: tuple[tuple[str, str], ...] = ()
    identity_redirect_receipts: tuple[IdentityRedirectReceipt, ...] = ()
    final_state_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation_audit_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class _UnionFind:
    def __init__(self, keys: Iterable[str]) -> None:
        self.parent = {key: key for key in keys}

    def find(self, key: str) -> str:
        parent = self.parent[key]
        if parent != key:
            self.parent[key] = self.find(parent)
        return self.parent[key]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        smaller, larger = sorted((left_root, right_root))
        self.parent[larger] = smaller


class PaperIdentityResolver:
    """Resolve paper records through one issuer-bound repository authority."""

    def __init__(
        self,
        *,
        authority: PaperIdentityAuthorityPort | None = None,
        identity_authority: PaperIdentityAuthorityPort | None = None,
    ) -> None:
        selected = authority or identity_authority
        trusted = require_repository_paper_authority(selected)
        assert isinstance(trusted, RepositoryPaperAuthority)
        self._authority = trusted

    @staticmethod
    def _record_blockers(
        record: PaperSourceRecord,
        authority: EvidenceAuthorityPort,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> tuple[str, ...]:
        blockers: list[str] = []
        if record.dossier_id != dossier_id:
            blockers.append("cross_dossier_record")
        if record.privacy_scope != privacy_scope:
            blockers.append("privacy_scope_mismatch")
        if not record.evidence_ids:
            blockers.append("identity_evidence_missing")
        expected_claim = content_sha256(_paper_identity_claim_payload(record))
        for evidence_id in record.evidence_ids:
            blockers.extend(
                receipt_blockers(
                    authority.get_receipt(evidence_id),
                    evidence_id=evidence_id,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    authorization_scope="identity",
                    subject_id=record.record_id,
                    object_id=record.record_id,
                    predicate="paper_identity",
                    claim_sha256=expected_claim,
                )
            )
        return tuple(dict.fromkeys(blockers))

    @staticmethod
    def _hard_ids(record: PaperSourceRecord) -> dict[str, str]:
        return {
            kind: value
            for kind, value in record.external_ids
            if kind in _HARD_ID_KINDS
        }

    @staticmethod
    def _component_conflicts(
        records: tuple[PaperSourceRecord, ...],
    ) -> tuple[str, ...]:
        conflicts: list[str] = []
        for kind in _HARD_ID_KINDS:
            values = {
                value
                for record in records
                for record_kind, value in record.external_ids
                if record_kind == kind
            }
            if len(values) > 1:
                conflicts.append(f"conflicting_{kind}")
        if len(records) > 1:
            author_sets = [set(record.normalized_authors) for record in records]
            if any(
                left != right
                for index, left in enumerate(author_sets)
                for right in author_sets[index + 1 :]
            ):
                conflicts.append("incompatible_authorship")
            years = [record.publication_year for record in records]
            if max(years) - min(years) > 1:
                conflicts.append("incompatible_publication_dates")
        return tuple(dict.fromkeys(conflicts))

    @staticmethod
    def _paper_id(
        external_ids: tuple[tuple[str, str], ...],
        records: tuple[PaperSourceRecord, ...],
    ) -> str:
        by_kind = dict(external_ids)
        for kind in _HARD_ID_KINDS:
            if kind in by_kind:
                return "paper_" + _digest(
                    {"kind": kind, "value": by_kind[kind]}
                )[:24]
        return "paper_" + _digest(
            {
                "title": records[0].normalized_title,
                "authors": records[0].normalized_authors,
                "year": records[0].publication_year,
            }
        )[:24]

    def _provisional(
        self,
        records: tuple[PaperSourceRecord, ...],
    ) -> CanonicalPaperIdentity:
        external_ids = tuple(
            sorted(
                {
                    external_id
                    for record in records
                    for external_id in record.external_ids
                }
            )
        )
        titles = tuple(sorted({record.title for record in records}))
        authors = tuple(
            sorted(
                {author for record in records for author in record.authors},
                key=lambda value: (_normalized_author(value), value),
            )
        )
        evidence_ids = tuple(
            sorted(
                {
                    evidence_id
                    for record in records
                    for evidence_id in record.evidence_ids
                }
            )
        )
        payload = {
            "external_ids": external_ids,
            "titles": titles,
            "authors": tuple(_normalized_author(item) for item in authors),
            "publication_dates": tuple(
                sorted({record.publication_date for record in records})
            ),
            "versions": tuple(
                sorted(
                    {
                        record.arxiv_version
                        for record in records
                        if record.arxiv_version
                    }
                )
            ),
            "source_record_ids": tuple(
                sorted(record.record_id for record in records)
            ),
            "evidence_ids": evidence_ids,
            "privacy_scope": records[0].privacy_scope,
        }
        return CanonicalPaperIdentity(
            paper_id=self._paper_id(external_ids, records),
            external_ids=external_ids,
            title=titles[0],
            title_aliases=titles,
            authors=authors,
            publication_dates=payload["publication_dates"],
            version_history=payload["versions"],
            source_record_ids=payload["source_record_ids"],
            evidence_ids=evidence_ids,
            unresolved_conflicts=(),
            privacy_scope=records[0].privacy_scope,
            identity_receipt_sha256=_digest(payload),
            authority_receipt_sha256="0" * 64,
        )

    @staticmethod
    def _canonical_from_authority(
        receipt: IdentityAuthorityReceipt,
    ) -> CanonicalPaperIdentity:
        titles = receipt.titles
        if not titles:
            raise IdentityAuthorityIntegrityError(
                f"identity {receipt.paper_id} has no retained title history"
            )
        title = min(titles, key=lambda value: (len(value), value))
        return CanonicalPaperIdentity(
            paper_id=receipt.paper_id,
            external_ids=receipt.external_ids,
            title=title,
            title_aliases=titles,
            authors=receipt.authors,
            publication_dates=receipt.publication_dates,
            version_history=receipt.version_history,
            source_record_ids=receipt.source_record_ids,
            evidence_ids=receipt.evidence_ids,
            unresolved_conflicts=(),
            privacy_scope=receipt.privacy_scope,
            identity_receipt_sha256=receipt.identity_receipt_sha256,
            authority_receipt_sha256=receipt.authority_receipt_sha256,
        )

    @staticmethod
    def _alias_candidates(
        records: tuple[PaperSourceRecord, ...],
        components: Mapping[str, str],
    ) -> tuple[PaperAliasCandidate, ...]:
        records_by_id = {record.record_id: record for record in records}
        grams_by_id = {
            record.record_id: {
                record.normalized_title[index : index + 3]
                for index in range(max(1, len(record.normalized_title) - 2))
            }
            for record in records
        }
        inverted: dict[str, list[str]] = defaultdict(list)
        tokens_by_id = {
            record.record_id: {
                token
                for token in record.normalized_title.split()
                if len(token) >= 3
            }
            for record in records
        }
        token_inverted: dict[str, list[str]] = defaultdict(list)
        for record_id, grams in grams_by_id.items():
            for gram in sorted(grams):
                inverted[gram].append(record_id)
            for token in sorted(tokens_by_id[record_id]):
                token_inverted[token].append(record_id)
        groups: dict[str, list[str]] = defaultdict(list)
        for record_id, grams in grams_by_id.items():
            for gram in [
                item
                for item in sorted(grams, key=lambda item: (len(inverted[item]), item))
                if len(inverted[item]) <= 4
            ][:4]:
                groups[f"gram:{gram}"].append(record_id)
            for token in [
                item
                for item in sorted(
                    tokens_by_id[record_id],
                    key=lambda item: (len(token_inverted[item]), item),
                )
                if len(token_inverted[item]) <= 4
            ][:3]:
                groups[f"token:{token}"].append(record_id)
        pairs: set[tuple[str, str]] = set()
        for record_ids in groups.values():
            ordered = sorted(record_ids)
            pairs.update(
                (left, right)
                for index, left in enumerate(ordered)
                for right in ordered[index + 1 :]
            )
        exact_groups: dict[str, list[str]] = defaultdict(list)
        for record in records:
            exact_groups[record.normalized_title].append(record.record_id)
        for record_ids in exact_groups.values():
            ordered = sorted(record_ids)
            pairs.update(zip(ordered, ordered[1:], strict=False))
        candidates: list[PaperAliasCandidate] = []
        for left_id, right_id in sorted(pairs):
            if components[left_id] == components[right_id]:
                continue
            left = records_by_id[left_id]
            right = records_by_id[right_id]
            overlap = len(grams_by_id[left_id] & grams_by_id[right_id])
            minimum = min(len(grams_by_id[left_id]), len(grams_by_id[right_id]))
            if overlap < max(2, minimum // 2):
                continue
            similarity = SequenceMatcher(
                None,
                left.normalized_title,
                right.normalized_title,
            ).ratio()
            if similarity < 0.82:
                continue
            reason = (
                "exact_title_incompatible_authors_or_year"
                if (
                    left.normalized_title == right.normalized_title
                    and (
                        left.normalized_authors != right.normalized_authors
                        or left.publication_year != right.publication_year
                    )
                )
                else "fuzzy_title_only"
            )
            candidates.append(
                PaperAliasCandidate(
                    record_ids=(left_id, right_id),
                    similarity=round(similarity, 8),
                    reasons=(reason,),
                    required_evidence=(
                        "publisher_or_author_cross_reference",
                        "matching_hard_identifier",
                    ),
                )
            )
        return tuple(candidates)

    @staticmethod
    def _empty_resolution(
        failures: list[UnresolvedPaperRecord],
    ) -> PaperIdentityResolution:
        unresolved = tuple(sorted(failures, key=lambda item: item.record_id))
        final_state_payload = {
            "canonical_papers": [],
            "alias_candidates": [],
            "unresolved_records": [
                item.model_dump(mode="json")
                for item in unresolved
            ],
        }
        operation_payload = {
            **final_state_payload,
            "identity_redirects": (),
            "identity_redirect_receipts": (),
        }
        final_state_sha256 = _digest(final_state_payload)
        operation_audit_sha256 = _digest(operation_payload)
        return PaperIdentityResolution(
            canonical_papers=(),
            alias_candidates=(),
            unresolved_records=unresolved,
            final_state_sha256=final_state_sha256,
            operation_audit_sha256=operation_audit_sha256,
            result_sha256=operation_audit_sha256,
        )

    def resolve(
        self,
        records: Iterable[Mapping[str, Any]],
        *,
        evidence: EvidenceAuthorityPort | None = None,
        dossier_id: str | None = None,
        privacy_scope: str | None = None,
    ) -> PaperIdentityResolution:
        authority = require_repository_paper_authority(self._authority)
        if evidence is not None:
            selected = require_repository_paper_authority(evidence)
            if selected is not authority:
                raise TypeError(
                    "repository authority attestation must belong to the "
                    "resolver authority instance"
                )
        raw_records = tuple(records)
        supplied_ids = [
            str(raw.get("record_id") or "").strip()
            for raw in raw_records
            if str(raw.get("record_id") or "").strip()
        ]
        duplicates = sorted(
            item for item in set(supplied_ids) if supplied_ids.count(item) > 1
        )
        if duplicates:
            raise ValueError("duplicate record id: " + ", ".join(duplicates))
        parsed: list[PaperSourceRecord] = []
        failures: list[UnresolvedPaperRecord] = []
        for index, raw in enumerate(raw_records):
            try:
                parsed.append(_parse_paper_source_record(raw))
            except (TypeError, ValueError) as exc:
                failures.append(
                    UnresolvedPaperRecord(
                        record_id=str(raw.get("record_id") or f"record-{index}"),
                        reasons=(f"invalid_source_record:{type(exc).__name__}",),
                        evidence_ids=ordered_strings(raw.get("evidence_ids")),
                    )
                )
        parsed_records = tuple(sorted(parsed, key=lambda item: item.record_id))
        if not parsed_records:
            return self._empty_resolution(failures)

        dossier_ids = {record.dossier_id for record in parsed_records}
        scopes = {record.privacy_scope for record in parsed_records}
        if dossier_id is None and len(dossier_ids) == 1:
            dossier_id = next(iter(dossier_ids))
        if privacy_scope is None and len(scopes) == 1:
            privacy_scope = next(iter(scopes))
        mixed_scope = dossier_id is None or privacy_scope is None
        dossier_id = str(dossier_id or "")
        privacy_scope = (
            normalize_privacy_scope(privacy_scope)
            if privacy_scope is not None
            else ""
        )
        eligible: list[PaperSourceRecord] = []
        for record in parsed_records:
            blockers = (
                ("mixed_scope_requires_explicit_target",)
                if mixed_scope
                else self._record_blockers(
                    record,
                    authority,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                )
            )
            if blockers:
                failures.append(
                    UnresolvedPaperRecord(
                        record_id=record.record_id,
                        reasons=blockers,
                        evidence_ids=record.evidence_ids,
                    )
                )
            else:
                eligible.append(record)
        eligible_records = tuple(eligible)
        union_find = _UnionFind(record.record_id for record in eligible_records)
        hard_index: dict[tuple[str, str], str] = {}
        for record in eligible_records:
            for kind, value in self._hard_ids(record).items():
                key = (kind, value)
                if key in hard_index:
                    union_find.union(record.record_id, hard_index[key])
                else:
                    hard_index[key] = record.record_id
        exact_index: dict[tuple[str, tuple[str, ...], int], str] = {}
        by_id = {record.record_id: record for record in eligible_records}
        for record in eligible_records:
            key = (
                record.normalized_title,
                record.normalized_authors,
                record.publication_year,
            )
            if key not in exact_index:
                exact_index[key] = record.record_id
                continue
            left = by_id[exact_index[key]]
            left_ids = self._hard_ids(left)
            right_ids = self._hard_ids(record)
            incompatible = any(
                kind in left_ids
                and kind in right_ids
                and left_ids[kind] != right_ids[kind]
                for kind in _HARD_ID_KINDS
            )
            if not incompatible:
                union_find.union(record.record_id, left.record_id)

        grouped: dict[str, list[PaperSourceRecord]] = defaultdict(list)
        for record in eligible_records:
            grouped[union_find.find(record.record_id)].append(record)
        component_roots = {
            record.record_id: union_find.find(record.record_id)
            for record in eligible_records
        }
        authority_receipts: dict[str, IdentityAuthorityReceipt] = {}
        redirects: list[IdentityRedirectReceipt] = []
        for component in sorted(grouped.values(), key=lambda item: item[0].record_id):
            component_records = tuple(sorted(component, key=lambda item: item.record_id))
            conflicts = self._component_conflicts(component_records)
            if conflicts:
                failures.extend(
                    UnresolvedPaperRecord(
                        record_id=record.record_id,
                        reasons=conflicts,
                        evidence_ids=record.evidence_ids,
                    )
                    for record in component_records
                )
                continue
            provisional = self._provisional(component_records)
            record_claims = tuple(
                IdentityRecordClaim(
                    record_id=record.record_id,
                    claim_sha256=content_sha256(
                        _paper_identity_claim_payload(record)
                    ),
                    title=record.title,
                    normalized_title=record.normalized_title,
                    authors=record.authors,
                    normalized_authors=record.normalized_authors,
                    publication_date=record.publication_date,
                    publication_year=record.publication_year,
                    external_ids=record.external_ids,
                    arxiv_version=record.arxiv_version,
                    evidence_ids=record.evidence_ids,
                )
                for record in component_records
            )
            record_hashes = tuple(
                sorted(item.claim_sha256 for item in record_claims)
            )
            evidence_receipts = tuple(
                receipt
                for record in component_records
                for evidence_id in record.evidence_ids
                if (receipt := authority.get_receipt(evidence_id)) is not None
            )
            evidence_claims = tuple(
                sorted(
                    {
                        str(
                            receipt.claim_payload_sha256
                            or receipt.claim_sha256
                        )
                        for receipt in evidence_receipts
                    }
                )
            )
            claim = IdentityComponentClaim(
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                candidate_paper_id=provisional.paper_id,
                external_ids=provisional.external_ids,
                source_record_ids=provisional.source_record_ids,
                record_external_ids=tuple(
                    (
                        record.record_id,
                        tuple(sorted(record.external_ids)),
                    )
                    for record in component_records
                ),
                identity_receipt_sha256=provisional.identity_receipt_sha256,
                record_claims=record_claims,
                record_claim_sha256s=record_hashes,
                evidence_receipt_ids=tuple(
                    sorted({receipt.id for receipt in evidence_receipts})
                ),
                evidence_claim_sha256s=evidence_claims,
                bridge_claim_sha256=content_sha256(
                    {
                        "dossier_id": dossier_id,
                        "privacy_scope": privacy_scope,
                        "identity_receipt_sha256": provisional.identity_receipt_sha256,
                        "record_claim_sha256s": record_hashes,
                        "evidence_claim_sha256s": evidence_claims,
                    }
                ),
            )
            try:
                decision: IdentityAuthorityDecision = self._authority.assign(claim)
            except IdentityAuthorityConflict as exc:
                failures.extend(
                    UnresolvedPaperRecord(
                        record_id=record.record_id,
                        reasons=(f"identity_authority_conflict:{exc}",),
                        evidence_ids=record.evidence_ids,
                    )
                    for record in component_records
                )
                continue
            current = authority_receipts.get(decision.paper_id)
            if (
                current is None
                or decision.identity_receipt.revision > current.revision
            ):
                authority_receipts[decision.paper_id] = decision.identity_receipt
            component_roots.update(
                {
                    record.record_id: decision.paper_id
                    for record in component_records
                }
            )
            redirects.extend(decision.redirect_receipts)

        aliases = self._alias_candidates(eligible_records, component_roots)
        canonical = tuple(
            sorted(
                (
                    self._canonical_from_authority(receipt)
                    for receipt in authority_receipts.values()
                ),
                key=lambda item: item.paper_id,
            )
        )
        unresolved = tuple(
            sorted(failures, key=lambda item: (item.record_id, item.reasons))
        )
        redirect_receipts = tuple(
            sorted(
                {
                    item.authority_receipt_sha256: item
                    for item in redirects
                }.values(),
                key=lambda item: (item.source_paper_id, item.target_paper_id),
            )
        )
        normalized_redirects = tuple(
            (item.source_paper_id, item.target_paper_id)
            for item in redirect_receipts
        )
        final_state_payload = {
            "canonical_papers": [
                item.model_dump(mode="json")
                for item in canonical
            ],
            "alias_candidates": [
                item.model_dump(mode="json")
                for item in aliases
            ],
            "unresolved_records": [
                item.model_dump(mode="json")
                for item in unresolved
            ],
        }
        operation_payload = {
            **final_state_payload,
            "identity_redirects": normalized_redirects,
            "identity_redirect_receipts": [
                item.model_dump(mode="json")
                for item in redirect_receipts
            ],
        }
        final_state_sha256 = _digest(final_state_payload)
        operation_audit_sha256 = _digest(operation_payload)
        return PaperIdentityResolution(
            canonical_papers=canonical,
            alias_candidates=aliases,
            unresolved_records=unresolved,
            identity_redirects=normalized_redirects,
            identity_redirect_receipts=redirect_receipts,
            final_state_sha256=final_state_sha256,
            operation_audit_sha256=operation_audit_sha256,
            result_sha256=operation_audit_sha256,
        )


__all__ = [
    "CanonicalPaperIdentity",
    "IdentityAuthorityConflict",
    "IdentityAuthorityDecision",
    "IdentityAuthorityIntegrityError",
    "IdentityAuthorityReceipt",
    "IdentityComponentClaim",
    "IdentityRecordClaim",
    "IdentityRedirectReceipt",
    "PaperAliasCandidate",
    "PaperIdentityAuthorityPort",
    "PaperIdentityResolution",
    "PaperIdentityResolver",
    "PaperSourceRecord",
    "SQLitePaperIdentityAuthority",
    "UnresolvedPaperRecord",
    "paper_identity_claim_sha256",
    "paper_identity_claim_payload",
]
