from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from getinfo.paper_atlas.authority_models import (
    HARD_ID_KINDS,
    IdentityAuthorityConflict,
    IdentityAuthorityDecision,
    IdentityAuthorityIntegrityError,
    IdentityAuthorityReceipt,
    IdentityComponentClaim,
    IdentityRecordClaim,
    IdentityRedirectReceipt,
)
from getinfo.paper_atlas.integrity import canonical_json, content_sha256, hmac_sha256


_HARD_ID_KINDS = HARD_ID_KINDS


class IdentityAuthorityMixin:
    """Identity assignment over the host authority's migrated SQL repository."""

    issuer_id: str
    _signing_key: bytes

    def _transaction(self): ...  # pragma: no cover - supplied by repository host

    def _sql(self, statement: str) -> str: ...  # pragma: no cover

    def _execute_one(
        self,
        executor: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None: ...  # pragma: no cover

    def _execute_all(
        self,
        executor: Any,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]: ...  # pragma: no cover

    def _signed_identity(
        self,
        body: Mapping[str, Any],
    ) -> IdentityAuthorityReceipt:
        normalized = dict(body)
        stable_state = {
            key: value
            for key, value in normalized.items()
            if key
            not in {
                "created_sequence",
                "revision",
                "predecessor_receipt_sha256",
            }
        }
        receipt_sha256 = content_sha256(stable_state)
        signed_payload = {
            "issuer_id": self.issuer_id,
            "authority_receipt_sha256": receipt_sha256,
            "body": normalized,
        }
        return IdentityAuthorityReceipt.model_validate(
            {
                **normalized,
                "authority_receipt_sha256": receipt_sha256,
                "authority_signature_sha256": hmac_sha256(
                    self._signing_key,
                    signed_payload,
                ),
            }
        )

    def _signed_redirect(
        self,
        body: Mapping[str, Any],
    ) -> IdentityRedirectReceipt:
        normalized = dict(body)
        receipt_sha256 = content_sha256(normalized)
        signed_payload = {
            "issuer_id": self.issuer_id,
            "authority_receipt_sha256": receipt_sha256,
            "body": normalized,
        }
        return IdentityRedirectReceipt.model_validate(
            {
                **normalized,
                "authority_receipt_sha256": receipt_sha256,
                "authority_signature_sha256": hmac_sha256(
                    self._signing_key,
                    signed_payload,
                ),
            }
        )

    def _verify_identity_row(
        self,
        row: Mapping[str, Any],
    ) -> IdentityAuthorityReceipt:
        try:
            body = json.loads(str(row["payload_json"]))
            receipt = self._signed_identity(body)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise IdentityAuthorityIntegrityError(
                f"invalid identity authority receipt for {row['paper_id']}"
            ) from exc
        if (
            receipt.issuer_id != self.issuer_id
            or receipt.issuer_id != row["issuer_id"]
            or receipt.dossier_id != row["dossier_id"]
            or receipt.privacy_scope != row["privacy_scope"]
            or receipt.paper_id != row["paper_id"]
            or receipt.revision != int(row["revision"])
            or (
                "predecessor_receipt_sha256" in row
                and str(receipt.predecessor_receipt_sha256 or "")
                != str(row.get("predecessor_receipt_sha256") or "")
            )
            or receipt.authority_receipt_sha256 != row["receipt_sha256"]
            or receipt.authority_signature_sha256 != row["signature_sha256"]
        ):
            raise IdentityAuthorityIntegrityError(
                f"identity authority signature mismatch for {row['paper_id']}"
            )
        return receipt

    def _verify_redirect_row(
        self,
        row: Mapping[str, Any],
    ) -> IdentityRedirectReceipt:
        try:
            body = json.loads(str(row["payload_json"]))
            receipt = self._signed_redirect(body)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise IdentityAuthorityIntegrityError(
                f"invalid identity redirect receipt for {row['source_paper_id']}"
            ) from exc
        if (
            receipt.issuer_id != self.issuer_id
            or receipt.issuer_id != row["issuer_id"]
            or receipt.dossier_id != row["dossier_id"]
            or receipt.privacy_scope != row["privacy_scope"]
            or receipt.source_paper_id != row["source_paper_id"]
            or receipt.target_paper_id != row["target_paper_id"]
            or receipt.authority_receipt_sha256 != row["receipt_sha256"]
            or receipt.authority_signature_sha256 != row["signature_sha256"]
        ):
            raise IdentityAuthorityIntegrityError(
                "identity redirect signature mismatch for "
                f"{row['source_paper_id']}"
            )
        return receipt

    def _load_identity_history(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> dict[str, IdentityAuthorityReceipt]:
        rows = self._execute_all(
            executor,
            """
            SELECT dossier_id, privacy_scope, paper_id, revision, issuer_id,
                   payload_json, receipt_sha256, signature_sha256
            FROM paper_identity_authority_history
            WHERE dossier_id = ? AND privacy_scope = ?
            ORDER BY paper_id, revision
            """,
            (dossier_id, privacy_scope),
        )
        receipts = tuple(self._verify_identity_row(row) for row in rows)
        by_paper: dict[str, list[IdentityAuthorityReceipt]] = defaultdict(list)
        for receipt in receipts:
            by_paper[receipt.paper_id].append(receipt)
        for paper_id, chain in by_paper.items():
            revisions = [item.revision for item in chain]
            if revisions != list(range(1, len(chain) + 1)):
                raise IdentityAuthorityIntegrityError(
                    f"identity receipt revision gap for {paper_id}"
                )
            for index, receipt in enumerate(chain):
                expected_predecessor = (
                    None
                    if index == 0
                    else chain[index - 1].authority_receipt_sha256
                )
                if receipt.predecessor_receipt_sha256 != expected_predecessor:
                    raise IdentityAuthorityIntegrityError(
                        f"identity receipt predecessor history is invalid for {paper_id}"
                    )
        return {
            receipt.authority_receipt_sha256: receipt
            for receipt in receipts
        }

    def _load_identities(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
        history: Mapping[str, IdentityAuthorityReceipt],
    ) -> dict[str, IdentityAuthorityReceipt]:
        rows = self._execute_all(
            executor,
            """
            SELECT dossier_id, privacy_scope, paper_id, issuer_id, payload_json,
                   receipt_sha256, signature_sha256, revision,
                   predecessor_receipt_sha256
            FROM paper_identity_authority
            WHERE dossier_id = ? AND privacy_scope = ?
            ORDER BY paper_id
            """,
            (dossier_id, privacy_scope),
        )
        identities = {
            receipt.paper_id: receipt
            for receipt in (self._verify_identity_row(row) for row in rows)
        }
        history_by_paper: dict[str, list[IdentityAuthorityReceipt]] = defaultdict(list)
        for receipt in history.values():
            history_by_paper[receipt.paper_id].append(receipt)
        if set(history_by_paper) != set(identities):
            raise IdentityAuthorityIntegrityError(
                "identity current/history paper sets differ"
            )
        for paper_id, current in identities.items():
            chain = sorted(
                history_by_paper[paper_id],
                key=lambda item: item.revision,
            )
            if not chain or chain[-1] != current:
                raise IdentityAuthorityIntegrityError(
                    f"current identity receipt is not the complete history head for {paper_id}"
                )
        return identities

    def _load_redirects(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
        identities: Mapping[str, IdentityAuthorityReceipt],
        history: Mapping[str, IdentityAuthorityReceipt],
    ) -> dict[str, IdentityRedirectReceipt]:
        rows = self._execute_all(
            executor,
            """
            SELECT dossier_id, privacy_scope, source_paper_id, target_paper_id,
                   issuer_id, payload_json, receipt_sha256, signature_sha256
            FROM paper_identity_redirect_authority
            WHERE dossier_id = ? AND privacy_scope = ?
            ORDER BY source_paper_id
            """,
            (dossier_id, privacy_scope),
        )
        redirects = {
            receipt.source_paper_id: receipt
            for receipt in (self._verify_redirect_row(row) for row in rows)
        }
        known_ids = set(identities)
        for receipt in redirects.values():
            if {
                receipt.source_paper_id,
                receipt.target_paper_id,
            } - known_ids:
                raise IdentityAuthorityIntegrityError(
                    "identity redirect references an unknown authority identity"
                )
            source_receipt = history.get(receipt.source_authority_receipt_sha256)
            target_receipt = history.get(receipt.target_authority_receipt_sha256)
            if (
                source_receipt is None
                or source_receipt.paper_id != receipt.source_paper_id
                or target_receipt is None
                or target_receipt.paper_id != receipt.target_paper_id
            ):
                raise IdentityAuthorityIntegrityError(
                    "identity redirect is not bound to authenticated identity history"
                )
        for source in redirects:
            visited: set[str] = set()
            current = source
            while current in redirects:
                if current in visited:
                    raise IdentityAuthorityIntegrityError(
                        "identity redirect authority contains a cycle"
                    )
                visited.add(current)
                current = redirects[current].target_paper_id
        return redirects

    def _lock_identity_scope(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> None:
        lock_sql = """
            SELECT revision
            FROM paper_identity_scope_locks
            WHERE dossier_id = ? AND privacy_scope = ?
        """
        if getattr(self, "dialect", "sqlite") == "postgres":
            lock_sql += " FOR UPDATE"
        row = self._execute_one(
            executor,
            lock_sql,
            (dossier_id, privacy_scope),
        )
        if row is None:
            raise IdentityAuthorityIntegrityError(
                "identity authority scope lock is missing"
            )
        prior_revision = int(row["revision"])
        cursor = executor.execute(
            self._sql(
                """
                UPDATE paper_identity_scope_locks
                SET revision = ?
                WHERE dossier_id = ? AND privacy_scope = ? AND revision = ?
                """
            ),
            (
                prior_revision + 1,
                dossier_id,
                privacy_scope,
                prior_revision,
            ),
        )
        if int(cursor.rowcount or 0) != 1:
            raise IdentityAuthorityConflict(
                "identity_scope_serialization_conflict"
            )

    def _ensure_identity_scope_lock(
        self,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> None:
        """Create the scope row in a bounded transaction before contention."""

        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_identity_scope_locks
                      (dossier_id, privacy_scope, revision)
                    VALUES (?, ?, 0)
                    ON CONFLICT(dossier_id, privacy_scope) DO NOTHING
                    """
                ),
                (dossier_id, privacy_scope),
            )

    def _load_hard_id_ownership(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
        identities: Mapping[str, IdentityAuthorityReceipt],
        redirects: Mapping[str, IdentityRedirectReceipt],
    ) -> dict[tuple[str, str], str]:
        rows = self._execute_all(
            executor,
            """
            SELECT hard_id_kind, hard_id_value, paper_id
            FROM paper_identity_hard_id_ownership
            WHERE dossier_id = ? AND privacy_scope = ?
            ORDER BY hard_id_kind, hard_id_value
            """,
            (dossier_id, privacy_scope),
        )
        ownership = {
            (str(row["hard_id_kind"]), str(row["hard_id_value"])): str(
                row["paper_id"]
            )
            for row in rows
        }
        expected: dict[tuple[str, str], str] = {}
        per_owner_kind: dict[tuple[str, str], str] = {}
        for paper_id, receipt in identities.items():
            owner_id = self._root_id(paper_id, redirects)
            for kind, value in receipt.external_ids:
                if kind not in _HARD_ID_KINDS:
                    continue
                key = (kind, value)
                previous_owner = expected.get(key)
                if previous_owner is not None and previous_owner != owner_id:
                    raise IdentityAuthorityIntegrityError(
                        f"hard identifier {kind}:{value} has multiple owners"
                    )
                owner_kind = (owner_id, kind)
                previous_value = per_owner_kind.get(owner_kind)
                if previous_value is not None and previous_value != value:
                    raise IdentityAuthorityIntegrityError(
                        f"canonical identity {owner_id} has multiple {kind} values"
                    )
                expected[key] = owner_id
                per_owner_kind[owner_kind] = value
        if ownership != expected:
            raise IdentityAuthorityIntegrityError(
                "hard identifier ownership does not match identity authority"
            )
        return ownership

    def _replace_hard_id_ownership(
        self,
        executor: Any,
        *,
        dossier_id: str,
        privacy_scope: str,
        paper_id: str,
        prior_paper_ids: set[str],
        external_ids: set[tuple[str, str]],
    ) -> None:
        if prior_paper_ids:
            placeholders = ", ".join("?" for _ in prior_paper_ids)
            executor.execute(
                self._sql(
                    f"""
                    DELETE FROM paper_identity_hard_id_ownership
                    WHERE dossier_id = ? AND privacy_scope = ?
                      AND paper_id IN ({placeholders})
                    """
                ),
                (
                    dossier_id,
                    privacy_scope,
                    *sorted(prior_paper_ids),
                ),
            )
        created_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        for kind, value in sorted(external_ids):
            if kind not in _HARD_ID_KINDS:
                continue
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_identity_hard_id_ownership
                      (dossier_id, privacy_scope, hard_id_kind, hard_id_value,
                       paper_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    dossier_id,
                    privacy_scope,
                    kind,
                    value,
                    paper_id,
                    created_at,
                ),
            )

    @staticmethod
    def _validate_claim(claim: IdentityComponentClaim) -> None:
        record_ids = tuple(sorted(record.record_id for record in claim.record_claims))
        if len(record_ids) != len(set(record_ids)):
            raise IdentityAuthorityIntegrityError(
                "identity claim contains duplicate record ids"
            )
        if tuple(sorted(claim.source_record_ids)) != record_ids:
            raise IdentityAuthorityIntegrityError(
                "identity claim source records are not bound to record claims"
            )
        record_hashes = tuple(
            sorted(record.claim_sha256 for record in claim.record_claims)
        )
        if tuple(sorted(claim.record_claim_sha256s)) != record_hashes:
            raise IdentityAuthorityIntegrityError(
                "identity claim hashes are not bound to record claims"
            )
        record_external_ids = tuple(
            sorted(
                (
                    record.record_id,
                    tuple(sorted(record.external_ids)),
                )
                for record in claim.record_claims
            )
        )
        if tuple(sorted(claim.record_external_ids)) != record_external_ids:
            raise IdentityAuthorityIntegrityError(
                "identity claim identifiers are not bound to record claims"
            )
        external_ids = tuple(
            sorted(
                {
                    external_id
                    for record in claim.record_claims
                    for external_id in record.external_ids
                }
            )
        )
        if tuple(sorted(claim.external_ids)) != external_ids:
            raise IdentityAuthorityIntegrityError(
                "identity component identifiers are inconsistent"
            )
        expected_bridge = content_sha256(
            {
                "dossier_id": claim.dossier_id,
                "privacy_scope": claim.privacy_scope,
                "identity_receipt_sha256": claim.identity_receipt_sha256,
                "record_claim_sha256s": record_hashes,
                "evidence_claim_sha256s": tuple(
                    sorted(claim.evidence_claim_sha256s)
                ),
            }
        )
        if claim.bridge_claim_sha256 != expected_bridge:
            raise IdentityAuthorityIntegrityError(
                "identity bridge claim hash mismatch"
            )

    @staticmethod
    def _root_id(
        paper_id: str,
        redirects: Mapping[str, IdentityRedirectReceipt],
    ) -> str:
        current = paper_id
        while current in redirects:
            current = redirects[current].target_paper_id
        return current

    @classmethod
    def _matching_roots(
        cls,
        claim: IdentityComponentClaim,
        identities: Mapping[str, IdentityAuthorityReceipt],
        redirects: Mapping[str, IdentityRedirectReceipt],
    ) -> tuple[str, ...]:
        external_ids = set(claim.external_ids)
        record_claims = {
            (record.record_id, record.claim_sha256)
            for record in claim.record_claims
        }
        soft_keys = {
            (
                record.normalized_title,
                record.normalized_authors,
                record.publication_year,
            )
            for record in claim.record_claims
        }
        matches = {
            cls._root_id(paper_id, redirects)
            for paper_id, receipt in identities.items()
            if (
                external_ids.intersection(receipt.external_ids)
                or record_claims.intersection(
                    {
                        (record.record_id, record.claim_sha256)
                        for record in receipt.record_claims
                    }
                )
                or soft_keys.intersection(
                    {
                        (
                            record.normalized_title,
                            record.normalized_authors,
                            record.publication_year,
                        )
                        for record in receipt.record_claims
                    }
                )
            )
        }
        return tuple(sorted(matches))

    @staticmethod
    def _record_touches_identity(
        record: IdentityRecordClaim,
        identity: IdentityAuthorityReceipt,
    ) -> bool:
        current_ids = set(record.external_ids)
        return any(
            (
                current_ids.intersection(prior.external_ids)
                or (
                    record.record_id == prior.record_id
                    and record.claim_sha256 == prior.claim_sha256
                )
            )
            for prior in identity.record_claims
        )

    @classmethod
    def _has_authenticated_bridge(
        cls,
        claim: IdentityComponentClaim,
        matched: tuple[IdentityAuthorityReceipt, ...],
    ) -> bool:
        return any(
            all(cls._record_touches_identity(record, identity) for identity in matched)
            for record in claim.record_claims
        )

    @staticmethod
    def _hard_id_conflicts(
        claim: IdentityComponentClaim,
        matched: tuple[IdentityAuthorityReceipt, ...],
    ) -> tuple[str, ...]:
        values_by_kind: dict[str, set[str]] = defaultdict(set)
        for kind, value in claim.external_ids:
            if kind in _HARD_ID_KINDS:
                values_by_kind[kind].add(value)
        for identity in matched:
            for kind, value in identity.external_ids:
                if kind in _HARD_ID_KINDS:
                    values_by_kind[kind].add(value)
        return tuple(
            f"conflicting_{kind}"
            for kind in _HARD_ID_KINDS
            if len(values_by_kind[kind]) > 1
        )

    @staticmethod
    def _canonical_paper_id(
        external_ids: set[tuple[str, str]],
        *,
        fallback_paper_id: str,
    ) -> str:
        by_kind = dict(external_ids)
        for kind in _HARD_ID_KINDS:
            if kind in by_kind:
                return "paper_" + content_sha256(
                    {"kind": kind, "value": by_kind[kind]}
                )[:24]
        return fallback_paper_id

    @staticmethod
    def _metadata_is_compatible(
        claim: IdentityComponentClaim,
        matched: tuple[IdentityAuthorityReceipt, ...],
    ) -> bool:
        for identity in matched:
            for current in claim.record_claims:
                for prior in identity.record_claims:
                    if not set(current.external_ids).intersection(prior.external_ids):
                        continue
                    if (
                        current.normalized_authors != prior.normalized_authors
                        or abs(current.publication_year - prior.publication_year) > 1
                    ):
                        return False
        return True

    def _store_identity(
        self,
        executor: Any,
        receipt: IdentityAuthorityReceipt,
    ) -> None:
        body = receipt.model_dump(
            mode="json",
            exclude={
                "authority_receipt_sha256",
                "authority_signature_sha256",
            },
        )
        serialized = canonical_json(body)
        executor.execute(
            self._sql(
                """
                INSERT INTO paper_identity_authority_history
                  (dossier_id, privacy_scope, paper_id, revision, issuer_id,
                   payload_json, receipt_sha256, signature_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                receipt.dossier_id,
                receipt.privacy_scope,
                receipt.paper_id,
                receipt.revision,
                receipt.issuer_id,
                serialized,
                receipt.authority_receipt_sha256,
                receipt.authority_signature_sha256,
            ),
        )
        if receipt.revision == 1:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO paper_identity_authority
                      (dossier_id, privacy_scope, paper_id, issuer_id,
                       payload_json, receipt_sha256, signature_sha256, revision,
                       predecessor_receipt_sha256)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    receipt.dossier_id,
                    receipt.privacy_scope,
                    receipt.paper_id,
                    receipt.issuer_id,
                    serialized,
                    receipt.authority_receipt_sha256,
                    receipt.authority_signature_sha256,
                    receipt.revision,
                    receipt.predecessor_receipt_sha256,
                ),
            )
            return
        cursor = executor.execute(
            self._sql(
                """
                UPDATE paper_identity_authority
                SET issuer_id = ?,
                    payload_json = ?,
                    receipt_sha256 = ?,
                    signature_sha256 = ?,
                    revision = ?,
                    predecessor_receipt_sha256 = ?
                WHERE dossier_id = ?
                  AND privacy_scope = ?
                  AND paper_id = ?
                  AND revision = ?
                  AND receipt_sha256 = ?
                """
            ),
            (
                receipt.issuer_id,
                serialized,
                receipt.authority_receipt_sha256,
                receipt.authority_signature_sha256,
                receipt.revision,
                receipt.predecessor_receipt_sha256,
                receipt.dossier_id,
                receipt.privacy_scope,
                receipt.paper_id,
                receipt.revision - 1,
                receipt.predecessor_receipt_sha256,
            ),
        )
        if int(cursor.rowcount or 0) != 1:
            raise IdentityAuthorityConflict(
                "identity_predecessor_compare_and_swap_failed"
            )

    def _store_redirect(
        self,
        executor: Any,
        receipt: IdentityRedirectReceipt,
    ) -> None:
        body = receipt.model_dump(
            mode="json",
            exclude={
                "authority_receipt_sha256",
                "authority_signature_sha256",
            },
        )
        executor.execute(
            self._sql(
                """
                INSERT INTO paper_identity_redirect_authority
                  (dossier_id, privacy_scope, source_paper_id, target_paper_id,
                   issuer_id, payload_json, receipt_sha256, signature_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                receipt.dossier_id,
                receipt.privacy_scope,
                receipt.source_paper_id,
                receipt.target_paper_id,
                receipt.issuer_id,
                canonical_json(body),
                receipt.authority_receipt_sha256,
                receipt.authority_signature_sha256,
            ),
        )

    @staticmethod
    def _canonical_identity_payload(
        *,
        external_ids: set[tuple[str, str]],
        record_claims: Mapping[tuple[str, str], IdentityRecordClaim],
        evidence_ids: set[str],
        privacy_scope: str,
    ) -> dict[str, object]:
        records = tuple(record_claims[key] for key in sorted(record_claims))
        return {
            "external_ids": tuple(sorted(external_ids)),
            "titles": tuple(sorted({item.title for item in records if item.title})),
            "authors": tuple(
                sorted(
                    {author for item in records for author in item.authors},
                    key=lambda value: value.casefold(),
                )
            ),
            "publication_dates": tuple(
                sorted(
                    {
                        item.publication_date
                        for item in records
                        if item.publication_date
                    }
                )
            ),
            "version_history": tuple(
                sorted(
                    {
                        item.arxiv_version
                        for item in records
                        if item.arxiv_version
                    }
                )
            ),
            "source_record_ids": tuple(
                sorted({item.record_id for item in records})
            ),
            "evidence_ids": tuple(sorted(evidence_ids)),
            "privacy_scope": privacy_scope,
        }

    def assign(self, claim: IdentityComponentClaim) -> IdentityAuthorityDecision:
        self._validate_claim(claim)
        self._ensure_identity_scope_lock(
            dossier_id=claim.dossier_id,
            privacy_scope=claim.privacy_scope,
        )
        with self._transaction() as executor:
            self._lock_identity_scope(
                executor,
                dossier_id=claim.dossier_id,
                privacy_scope=claim.privacy_scope,
            )
            history = self._load_identity_history(
                executor,
                dossier_id=claim.dossier_id,
                privacy_scope=claim.privacy_scope,
            )
            identities = self._load_identities(
                executor,
                dossier_id=claim.dossier_id,
                privacy_scope=claim.privacy_scope,
                history=history,
            )
            redirects = self._load_redirects(
                executor,
                dossier_id=claim.dossier_id,
                privacy_scope=claim.privacy_scope,
                identities=identities,
                history=history,
            )
            ownership = self._load_hard_id_ownership(
                executor,
                dossier_id=claim.dossier_id,
                privacy_scope=claim.privacy_scope,
                identities=identities,
                redirects=redirects,
            )
            roots = self._matching_roots(claim, identities, redirects)
            matched = tuple(identities[paper_id] for paper_id in roots)
            hard_conflicts = self._hard_id_conflicts(claim, matched)
            if hard_conflicts:
                raise IdentityAuthorityConflict(hard_conflicts[0])
            if len(matched) > 1 and not self._has_authenticated_bridge(claim, matched):
                raise IdentityAuthorityConflict(
                    "multiple_prior_identities_without_authenticated_bridge"
                )
            if not self._metadata_is_compatible(claim, matched):
                raise IdentityAuthorityConflict(
                    "incompatible_prior_identity_metadata"
                )

            merged_external_ids = set(claim.external_ids)
            merged_record_hashes = set(claim.record_claim_sha256s)
            merged_records = {
                (record.record_id, record.claim_sha256): record
                for record in claim.record_claims
            }
            merged_evidence_claims = set(claim.evidence_claim_sha256s)
            merged_evidence_ids = set(claim.evidence_receipt_ids)
            for receipt in matched:
                merged_external_ids.update(receipt.external_ids)
                merged_record_hashes.update(receipt.record_claim_sha256s)
                merged_records.update(
                    {
                        (record.record_id, record.claim_sha256): record
                        for record in receipt.record_claims
                    }
                )
                merged_evidence_claims.update(receipt.evidence_claim_sha256s)
                merged_evidence_ids.update(receipt.evidence_ids)

            paper_id = self._canonical_paper_id(
                merged_external_ids,
                fallback_paper_id=claim.candidate_paper_id,
            )
            if paper_id in identities and paper_id not in roots:
                raise IdentityAuthorityConflict("canonical_paper_id_collision")
            for external_id in merged_external_ids:
                prior_owner = ownership.get(external_id)
                if prior_owner is not None and prior_owner not in roots:
                    raise IdentityAuthorityConflict(
                        f"hard_identifier_owned_by_another_identity:{external_id[0]}"
                    )
            if matched:
                created_sequence = min(
                    receipt.created_sequence for receipt in matched
                )
            else:
                created_sequence = (
                    max(
                        (
                            receipt.created_sequence
                            for receipt in identities.values()
                        ),
                        default=0,
                    )
                    + 1
                )

            canonical = self._canonical_identity_payload(
                external_ids=merged_external_ids,
                record_claims=merged_records,
                evidence_ids=merged_evidence_ids,
                privacy_scope=claim.privacy_scope,
            )
            current_target = identities.get(paper_id)
            if current_target is not None:
                revision = current_target.revision + 1
                predecessor = current_target.authority_receipt_sha256
            else:
                revision = 1
                predecessor = None
            receipt_body = {
                "issuer_id": self.issuer_id,
                "dossier_id": claim.dossier_id,
                "privacy_scope": claim.privacy_scope,
                "paper_id": paper_id,
                **canonical,
                "identity_receipt_sha256": content_sha256(canonical),
                "record_claims": tuple(
                    merged_records[key].model_dump(mode="json")
                    for key in sorted(merged_records)
                ),
                "record_claim_sha256s": tuple(sorted(merged_record_hashes)),
                "evidence_claim_sha256s": tuple(
                    sorted(merged_evidence_claims)
                ),
                "created_sequence": created_sequence,
                "revision": revision,
                "predecessor_receipt_sha256": predecessor,
            }
            identity_receipt = self._signed_identity(receipt_body)

            if current_target is not None and identity_receipt.model_dump(
                exclude={
                    "revision",
                    "predecessor_receipt_sha256",
                    "authority_receipt_sha256",
                    "authority_signature_sha256",
                }
            ) == current_target.model_dump(
                exclude={
                    "revision",
                    "predecessor_receipt_sha256",
                    "authority_receipt_sha256",
                    "authority_signature_sha256",
                }
            ):
                identity_receipt = current_target
                identity_changed = False
            else:
                self._store_identity(executor, identity_receipt)
                identity_changed = True

            created_redirects: list[IdentityRedirectReceipt] = []
            for receipt in sorted(matched, key=lambda item: item.paper_id):
                if receipt.paper_id == paper_id:
                    continue
                if receipt.paper_id in redirects:
                    existing = redirects[receipt.paper_id]
                    if existing.target_paper_id != paper_id:
                        raise IdentityAuthorityConflict(
                            "conflicting_authenticated_redirect"
                        )
                    created_redirects.append(existing)
                    continue
                redirect = self._signed_redirect(
                    {
                        "issuer_id": self.issuer_id,
                        "dossier_id": claim.dossier_id,
                        "privacy_scope": claim.privacy_scope,
                        "source_paper_id": receipt.paper_id,
                        "target_paper_id": paper_id,
                        "source_authority_receipt_sha256": (
                            receipt.authority_receipt_sha256
                        ),
                        "target_authority_receipt_sha256": (
                            identity_receipt.authority_receipt_sha256
                        ),
                        "bridge_claim_sha256": claim.bridge_claim_sha256,
                        "record_claim_sha256s": claim.record_claim_sha256s,
                        "evidence_claim_sha256s": claim.evidence_claim_sha256s,
                    }
                )
                self._store_redirect(executor, redirect)
                created_redirects.append(redirect)
            if identity_changed or created_redirects:
                self._replace_hard_id_ownership(
                    executor,
                    dossier_id=claim.dossier_id,
                    privacy_scope=claim.privacy_scope,
                    paper_id=paper_id,
                    prior_paper_ids={
                        receipt.paper_id for receipt in matched
                    }
                    | {paper_id},
                    external_ids=merged_external_ids,
                )
            return IdentityAuthorityDecision(
                paper_id=paper_id,
                identity_receipt=identity_receipt,
                redirect_receipts=tuple(created_redirects),
            )

    def get_identity_receipt(
        self,
        paper_id: str,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> IdentityAuthorityReceipt | None:
        with self._transaction() as executor:
            history = self._load_identity_history(
                executor,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            )
            identities = self._load_identities(
                executor,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                history=history,
            )
            self._load_redirects(
                executor,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
                identities=identities,
                history=history,
            )
            return identities.get(paper_id)


__all__ = ["IdentityAuthorityMixin"]
