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

from getinfo.paper_atlas.integrity import (
    EvidenceAuthorityPort,
    evidence_authority,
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
    result_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class PriorCanonicalIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    paper_id: str
    external_ids: tuple[tuple[str, str], ...] = ()
    source_record_ids: tuple[str, ...] = ()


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
    """Resolve paper records conservatively; ambiguity remains an inspectable candidate."""

    def _record(self, raw: Mapping[str, Any]) -> PaperSourceRecord:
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
            author_sets = [
                set(record.normalized_authors)
                for record in records
            ]
            for index, left in enumerate(author_sets):
                for right in author_sets[index + 1 :]:
                    overlap = len(left & right)
                    denominator = max(1, min(len(left), len(right)))
                    if overlap / denominator < 0.5:
                        conflicts.append("incompatible_authorship")
                        break
                if "incompatible_authorship" in conflicts:
                    break
            years = [record.publication_year for record in records]
            if max(years) - min(years) > 1:
                conflicts.append("incompatible_publication_dates")
        return tuple(conflicts)

    @staticmethod
    def _paper_id(
        external_ids: tuple[tuple[str, str], ...],
        records: tuple[PaperSourceRecord, ...],
    ) -> str:
        by_kind = dict(external_ids)
        for kind in _HARD_ID_KINDS:
            if kind in by_kind:
                seed = {"kind": kind, "value": by_kind[kind]}
                return "paper_" + _digest(seed)[:24]
        seed = {
            "title": records[0].normalized_title,
            "authors": records[0].normalized_authors,
            "year": records[0].publication_year,
        }
        return "paper_" + _digest(seed)[:24]

    def _canonical(
        self,
        records: tuple[PaperSourceRecord, ...],
        *,
        paper_id: str | None = None,
    ) -> CanonicalPaperIdentity:
        external_ids = tuple(
            sorted(
                {
                    (kind, value)
                    for record in records
                    for kind, value in record.external_ids
                }
            )
        )
        titles = tuple(sorted({record.title for record in records}))
        title = sorted(
            titles,
            key=lambda value: (
                -sum(1 for record in records if record.title == value),
                len(value),
                value,
            ),
        )[0]
        authors = tuple(
            sorted(
                {
                    author
                    for record in records
                    for author in record.authors
                },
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
            paper_id=paper_id or self._paper_id(external_ids, records),
            external_ids=external_ids,
            title=title,
            title_aliases=titles,
            authors=authors,
            publication_dates=payload["publication_dates"],
            version_history=payload["versions"],
            source_record_ids=payload["source_record_ids"],
            evidence_ids=evidence_ids,
            unresolved_conflicts=(),
            privacy_scope=records[0].privacy_scope,
            identity_receipt_sha256=_digest(payload),
        )

    @staticmethod
    def _prior_identity(
        raw: Mapping[str, Any],
    ) -> PriorCanonicalIdentity:
        paper_id = required_text(raw.get("paper_id"), "prior paper_id")
        external_ids: list[tuple[str, str]] = []
        supplied = raw.get("external_ids") or ()
        items = supplied.items() if isinstance(supplied, Mapping) else supplied
        for raw_kind, raw_value in items:
            kind = str(raw_kind).strip().casefold()
            value, _ = normalize_external_identifier(kind, raw_value)
            external_ids.append((kind, value))
        return PriorCanonicalIdentity(
            paper_id=paper_id,
            external_ids=tuple(sorted(set(external_ids))),
            source_record_ids=ordered_strings(raw.get("source_record_ids")),
        )

    @staticmethod
    def _normalized_redirects(
        redirects: Mapping[str, str] | None,
        prior_ids: set[str],
    ) -> tuple[dict[str, str], tuple[tuple[str, str], ...]]:
        supplied = {
            required_text(source, "identity redirect source"): required_text(
                target,
                "identity redirect target",
            )
            for source, target in (redirects or {}).items()
        }
        unknown = (set(supplied) | set(supplied.values())) - prior_ids
        if unknown:
            raise ValueError(
                "identity redirect references unknown prior paper id: "
                + ", ".join(sorted(unknown))
            )
        normalized: dict[str, str] = {}
        for source in sorted(supplied):
            visited: set[str] = set()
            target = source
            while target in supplied:
                if target in visited:
                    raise ValueError("identity redirect cycle")
                visited.add(target)
                target = supplied[target]
            normalized[source] = target
        return normalized, tuple(
            sorted(
                (source, target)
                for source, target in normalized.items()
                if source != target
            )
        )

    @staticmethod
    def _component_prior_ids(
        records: tuple[PaperSourceRecord, ...],
        prior_identities: tuple[PriorCanonicalIdentity, ...],
        redirects: Mapping[str, str],
    ) -> tuple[str, ...]:
        component_external_ids = {
            (kind, value)
            for record in records
            for kind, value in record.external_ids
        }
        component_record_ids = {record.record_id for record in records}
        matches: set[str] = set()
        for prior in prior_identities:
            if (
                component_external_ids & set(prior.external_ids)
                or component_record_ids & set(prior.source_record_ids)
            ):
                matches.add(redirects.get(prior.paper_id, prior.paper_id))
        return tuple(sorted(matches))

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
        candidate_groups: dict[str, list[str]] = defaultdict(list)
        maximum_block_frequency = 4
        for record_id, grams in grams_by_id.items():
            rarest = sorted(
                grams,
                key=lambda gram: (len(inverted[gram]), gram),
            )
            rarest = [
                gram
                for gram in rarest
                if len(inverted[gram]) <= maximum_block_frequency
            ][:4]
            for gram in rarest:
                candidate_groups[f"gram:{gram}"].append(record_id)
            rarest_tokens = sorted(
                tokens_by_id[record_id],
                key=lambda token: (len(token_inverted[token]), token),
            )
            rarest_tokens = [
                token
                for token in rarest_tokens
                if len(token_inverted[token]) <= maximum_block_frequency
            ][:3]
            for token in rarest_tokens:
                candidate_groups[f"token:{token}"].append(record_id)
        overlap_counts: dict[tuple[str, str], int] = defaultdict(int)
        candidate_pairs: set[tuple[str, str]] = set()
        for record_ids in candidate_groups.values():
            ordered = sorted(record_ids)
            for index, left_id in enumerate(ordered):
                for right_id in ordered[index + 1 :]:
                    candidate_pairs.add((left_id, right_id))
        exact_title_groups: dict[str, list[str]] = defaultdict(list)
        for record in records:
            exact_title_groups[record.normalized_title].append(record.record_id)
        for record_ids in exact_title_groups.values():
            ordered = sorted(record_ids)
            candidate_pairs.update(zip(ordered, ordered[1:], strict=False))
        for left_id, right_id in candidate_pairs:
            overlap_counts[(left_id, right_id)] = len(
                grams_by_id[left_id] & grams_by_id[right_id]
            )
        candidates: list[PaperAliasCandidate] = []
        for (left_id, right_id), overlap in sorted(overlap_counts.items()):
            left = records_by_id[left_id]
            right = records_by_id[right_id]
            if components[left_id] == components[right_id]:
                continue
            minimum_grams = min(
                len(grams_by_id[left_id]),
                len(grams_by_id[right_id]),
            )
            if overlap < max(2, minimum_grams // 2):
                continue
            similarity = SequenceMatcher(
                None,
                left.normalized_title,
                right.normalized_title,
            ).ratio()
            if similarity < 0.82:
                continue
            reasons: list[str] = []
            if left.normalized_title == right.normalized_title and (
                left.normalized_authors != right.normalized_authors
                or left.publication_year != right.publication_year
            ):
                reasons.append("exact_title_incompatible_authors_or_year")
            else:
                reasons.append("fuzzy_title_only")
            candidates.append(
                PaperAliasCandidate(
                    record_ids=(left_id, right_id),
                    similarity=round(similarity, 8),
                    reasons=tuple(reasons),
                    required_evidence=(
                        "publisher_or_author_cross_reference",
                        "matching_hard_identifier",
                    ),
                )
            )
        return tuple(
            sorted(
                candidates,
                key=lambda item: (item.record_ids, item.reasons),
            )
        )

    def resolve(
        self,
        records: Iterable[Mapping[str, Any]],
        *,
        evidence: EvidenceAuthorityPort
        | Iterable[Mapping[str, Any]]
        | None = None,
        dossier_id: str | None = None,
        privacy_scope: str | None = None,
        prior_identities: Iterable[Mapping[str, Any]] = (),
        identity_redirects: Mapping[str, str] | None = None,
    ) -> PaperIdentityResolution:
        raw_records = tuple(records)
        supplied_record_ids = [
            str(raw.get("record_id") or "").strip()
            for raw in raw_records
            if str(raw.get("record_id") or "").strip()
        ]
        duplicate_record_ids = sorted(
            record_id
            for record_id in set(supplied_record_ids)
            if supplied_record_ids.count(record_id) > 1
        )
        if duplicate_record_ids:
            raise ValueError(
                "duplicate record id: " + ", ".join(duplicate_record_ids)
            )
        authority = evidence_authority(evidence)
        parsed_prior = tuple(
            sorted(
                (
                    self._prior_identity(raw)
                    for raw in prior_identities
                ),
                key=lambda item: item.paper_id,
            )
        )
        prior_ids = [item.paper_id for item in parsed_prior]
        if len(prior_ids) != len(set(prior_ids)):
            raise ValueError("duplicate prior paper id")
        redirect_map, normalized_redirects = self._normalized_redirects(
            identity_redirects,
            set(prior_ids),
        )
        parsed: list[PaperSourceRecord] = []
        parse_failures: list[UnresolvedPaperRecord] = []
        for index, raw in enumerate(raw_records):
            try:
                parsed.append(self._record(raw))
            except (TypeError, ValueError) as exc:
                record_id = str(raw.get("record_id") or f"record-{index}")
                parse_failures.append(
                    UnresolvedPaperRecord(
                        record_id=record_id,
                        reasons=(f"invalid_source_record:{type(exc).__name__}",),
                        evidence_ids=ordered_strings(raw.get("evidence_ids")),
                    )
                )
        parsed_records = tuple(sorted(parsed, key=lambda item: item.record_id))
        if not parsed_records:
            payload = {
                "canonical_papers": [],
                "alias_candidates": [],
                "unresolved_records": [
                    item.model_dump(mode="json")
                    for item in sorted(
                        parse_failures,
                        key=lambda item: item.record_id,
                    )
                ],
                "identity_redirects": normalized_redirects,
            }
            return PaperIdentityResolution(
                canonical_papers=(),
                alias_candidates=(),
                unresolved_records=tuple(
                        sorted(parse_failures, key=lambda item: item.record_id)
                ),
                identity_redirects=normalized_redirects,
                result_sha256=_digest(payload),
            )

        dossier_ids = {record.dossier_id for record in parsed_records}
        privacy_scopes = {record.privacy_scope for record in parsed_records}
        if dossier_id is None and len(dossier_ids) == 1:
            dossier_id = next(iter(dossier_ids))
        if privacy_scope is None and len(privacy_scopes) == 1:
            privacy_scope = next(iter(privacy_scopes))
        mixed_scope_blocker = (
            dossier_id is None
            or privacy_scope is None
        )
        dossier_id = str(dossier_id or "")
        privacy_scope = (
            normalize_privacy_scope(privacy_scope)
            if privacy_scope is not None
            else ""
        )
        unresolved = list(parse_failures)
        eligible: list[PaperSourceRecord] = []
        for record in parsed_records:
            blockers = (
                ("mixed_scope_requires_explicit_target",)
                if mixed_scope_blocker
                else self._record_blockers(
                    record,
                    authority,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                )
            )
            if blockers:
                unresolved.append(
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

        exact_index: dict[
            tuple[str, tuple[str, ...], int],
            str,
        ] = {}
        eligible_by_id = {
            record.record_id: record
            for record in eligible_records
        }
        for record in eligible_records:
            key = (
                record.normalized_title,
                record.normalized_authors,
                record.publication_year,
            )
            if key in exact_index:
                left = eligible_by_id[exact_index[key]]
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
            else:
                exact_index[key] = record.record_id

        grouped: dict[str, list[PaperSourceRecord]] = defaultdict(list)
        for record in eligible_records:
            grouped[union_find.find(record.record_id)].append(record)
        canonical: list[CanonicalPaperIdentity] = []
        for component in sorted(grouped.values(), key=lambda value: value[0].record_id):
            component_records = tuple(
                sorted(component, key=lambda item: item.record_id)
            )
            conflicts = self._component_conflicts(component_records)
            prior_matches = self._component_prior_ids(
                component_records,
                parsed_prior,
                redirect_map,
            )
            if len(prior_matches) > 1:
                conflicts = (
                    *conflicts,
                    "multiple_prior_identities_require_redirect",
                )
            if conflicts:
                unresolved.extend(
                    UnresolvedPaperRecord(
                        record_id=record.record_id,
                        reasons=conflicts,
                        evidence_ids=record.evidence_ids,
                    )
                    for record in component_records
                )
                continue
            canonical.append(
                self._canonical(
                    component_records,
                    paper_id=prior_matches[0] if prior_matches else None,
                )
            )

        component_roots = {
            record.record_id: union_find.find(record.record_id)
            for record in eligible_records
        }
        aliases = self._alias_candidates(eligible_records, component_roots)
        canonical_tuple = tuple(
            sorted(canonical, key=lambda item: item.paper_id)
        )
        unresolved_tuple = tuple(
            sorted(unresolved, key=lambda item: (item.record_id, item.reasons))
        )
        payload = {
            "canonical_papers": [
                item.model_dump(mode="json")
                for item in canonical_tuple
            ],
            "alias_candidates": [
                item.model_dump(mode="json")
                for item in aliases
            ],
            "unresolved_records": [
                item.model_dump(mode="json")
                for item in unresolved_tuple
            ],
            "identity_redirects": normalized_redirects,
        }
        return PaperIdentityResolution(
            canonical_papers=canonical_tuple,
            alias_candidates=aliases,
            unresolved_records=unresolved_tuple,
            identity_redirects=normalized_redirects,
            result_sha256=_digest(payload),
        )


__all__ = [
    "CanonicalPaperIdentity",
    "PaperAliasCandidate",
    "PaperIdentityResolution",
    "PaperIdentityResolver",
    "PaperSourceRecord",
    "PriorCanonicalIdentity",
    "UnresolvedPaperRecord",
]
