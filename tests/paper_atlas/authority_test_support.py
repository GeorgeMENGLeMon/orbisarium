from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import tempfile
from collections.abc import Iterable, Mapping
from typing import Any

from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.paper_atlas.authority import (
    PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256,
    EvidenceAuthorityIntegrityError,
    RepositoryPaperAuthority,
)
from getinfo.paper_atlas.integrity import (
    EvidenceReceipt,
    canonical_json,
    content_sha256,
    lineage_source_assertion_payload,
    relation_endpoint_input_payload,
    relation_pair_assertion_payload,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_generated_design,
    opportunity_source_observation_payload,
)
from getinfo.paper_atlas.resolver import (
    PaperIdentityResolver,
    paper_identity_claim_payload,
)
from getinfo.storage.migration_runner import apply_migrations


def _pointer_part(value: object) -> str:
    return str(value).replace("~", "~0").replace("/", "~1")


def _admit_source_as_original(
    connection: sqlite3.Connection,
    *,
    source_evidence_id: str,
    dossier_id: str,
    commit: bool,
) -> None:
    """Back one legacy chunk with governed source, capture, and version rows."""

    row = connection.execute(
        """
        SELECT sd.id AS source_document_id, sd.source_url, sd.title,
               sd.privacy_scope, dc.id AS document_chunk_id, dc.text,
               dc.content_hash
        FROM dossier_evidence de
        JOIN source_documents sd ON sd.id = de.source_document_id
        JOIN document_chunks dc ON dc.id = de.document_chunk_id
        WHERE de.dossier_id = ? AND de.evidence_id = ?
        """,
        (dossier_id, source_evidence_id),
    ).fetchone()
    if row is None:
        raise ValueError(
            f"source evidence does not resolve to a chunk: {source_evidence_id}"
        )
    suffix = hashlib.sha256(
        source_evidence_id.encode("utf-8")
    ).hexdigest()[:24]
    source_id = f"governed-source-{suffix}"
    document_id = f"governed-document-{suffix}"
    version_id = f"governed-version-{suffix}"
    anchor_id = f"governed-anchor-{suffix}"
    capture_id = f"governed-capture-{suffix}"
    now = "2026-07-27T00:00:00Z"
    admission = {
        "source_id": source_id,
        "target_status": "canonical_verified",
        "trust_ceiling": "primary",
        "quality": {"authority": 1.0, "originality": 1.0},
        "blockers": [],
        "reasons": ["fixture represents an admitted original paper source"],
        "identity": {
            "identity_key": str(row["source_url"]),
            "canonical_url": str(row["source_url"]),
            "verified": True,
            "independent_evidence_count": 1,
            "evidence_ids": [capture_id],
            "conflicts": [],
        },
    }
    connection.execute(
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url,
           lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
           quality_json, admission_json, refresh_policy_json, created_at,
           updated_at, raw_json)
        VALUES (?, ?, ?, 'paper', ?, 'canonical_verified', 'primary', NULL,
                ?, ?, ?, '{}', ?, ?, ?)
        """,
        (
            source_id,
            str(row["source_url"]),
            str(row["title"]),
            str(row["source_url"]),
            str(row["privacy_scope"]),
            canonical_json(admission["quality"]),
            canonical_json(admission),
            now,
            now,
            canonical_json(
                {
                    "foresight_identity": {
                        "actor_id": source_id,
                        "actor_kind": "publisher",
                        "owner_id": source_id,
                        "independence_group": f"owner:{source_id}",
                        "canonical_work_id": str(row["source_url"]),
                        "provenance_kind": "primary_research",
                        "derivation_kind": "original",
                    }
                }
            ),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_identity_evidence
          (id, source_id, evidence_type, source_url, claim_text, confidence,
           verified, independent, observed_at, raw_json)
        VALUES (?, ?, 'fixture_identity', ?, ?, 1.0, 1, 1, ?, '{}')
        """,
        (
            f"governed-identity-evidence-{suffix}",
            source_id,
            str(row["source_url"]),
            "fixture source identity is independently verified",
            now,
        ),
    )
    connection.execute(
        """
        UPDATE source_documents
        SET raw_json=?
        WHERE id=?
        """,
        (
            canonical_json({"source_id": source_id}),
            str(row["source_document_id"]),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_capture_receipts_v2
          (id, source_id, success, captured_at, method, content_sha256,
           body_bytes, status_code, error_type, privacy_scope, raw_json)
        VALUES (?, ?, 1, ?, 'fixture-original-capture', ?, ?, 200, NULL, ?,
                '{}')
        """,
        (
            capture_id,
            source_id,
            now,
            str(row["content_hash"]),
            len(str(row["text"]).encode("utf-8")),
            str(row["privacy_scope"]),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_document_records_v2
          (id, canonical_url, source_id, title, author, publisher,
           privacy_scope, rights_basis, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, NULL, 'fixture publisher', ?,
                'private_review_required', ?, ?, '{}')
        """,
        (
            document_id,
            str(row["source_url"]),
            source_id,
            str(row["title"]),
            str(row["privacy_scope"]),
            now,
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO source_document_versions_v2
          (id, document_id, version_number, content_sha256, semantic_sha256,
           object_path, content_type, byte_count, capture_method, captured_at,
           privacy_scope, rights_basis, raw_json)
        VALUES (?, ?, 1, ?, ?, ?, 'text/plain', ?, 'fixture-original-capture',
                ?, ?, 'private_review_required', '{}')
        """,
        (
            version_id,
            document_id,
            str(row["content_hash"]),
            str(row["content_hash"]),
            f"fixtures/paper_atlas/{version_id}.txt",
            len(str(row["text"]).encode("utf-8")),
            now,
            str(row["privacy_scope"]),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_passage_anchors_v2
          (id, document_id, version_id, representation_id, anchor_key,
           block_index, block_type, start_offset, end_offset, text_sha256,
           preview_text, created_at, raw_json)
        VALUES (?, ?, ?, NULL, ?, 0, 'paragraph', 0, ?, ?, ?, ?, '{}')
        """,
        (
            anchor_id,
            document_id,
            version_id,
            str(row["document_chunk_id"]),
            len(str(row["text"])),
            str(row["content_hash"]),
            str(row["text"]),
            now,
        ),
    )
    if commit:
        connection.commit()


def admit_source_as_original(
    harness: AuthorityHarness,
    *,
    source_evidence_id: str,
    dossier_id: str = "dossier-paper",
) -> None:
    _admit_source_as_original(
        harness.connection,
        source_evidence_id=source_evidence_id,
        dossier_id=dossier_id,
        commit=True,
    )


def raw_source_claim(
    claim_payload: Mapping[str, Any],
) -> tuple[str, tuple[dict[str, object], ...]]:
    """Place fixture leaves in retained prose and return exact offsets."""

    parts: list[str] = []
    bindings: list[dict[str, object]] = []
    length = 0

    def append(value: str) -> None:
        nonlocal length
        parts.append(value)
        length += len(value)

    def emit(value: object, pointer: str) -> None:
        if isinstance(value, Mapping):
            if not value:
                emit_scalar("{}", "empty_object", pointer)
                return
            for key in sorted(value, key=str):
                emit(
                    value[key],
                    pointer + "/" + _pointer_part(key),
                )
            return
        if isinstance(value, (list, tuple)):
            if not value:
                emit_scalar("[]", "empty_array", pointer)
                return
            for index, item in enumerate(value):
                emit(item, pointer + f"/{index}")
            return
        if value is None:
            rendered = "null"
            decoder = "null"
        elif isinstance(value, bool):
            rendered = "true" if value else "false"
            decoder = "boolean"
        elif isinstance(value, int):
            rendered = str(value)
            decoder = "integer"
        elif isinstance(value, float):
            rendered = json.dumps(value, allow_nan=False)
            decoder = "number"
        else:
            rendered = str(value)
            decoder = "text"
        emit_scalar(rendered, decoder, pointer)

    def emit_scalar(rendered: str, decoder: str, pointer: str) -> None:
        append("The retained source records ")
        start = length
        append(rendered)
        bindings.append(
            {
                "json_pointer": pointer,
                "span_start": start,
                "span_end": length,
                "decoder": decoder,
            }
        )
        append(". ")

    append("Retained source excerpt. ")
    emit(dict(claim_payload), "")
    return "".join(parts), tuple(bindings)


def genuine_source_claim(
    *,
    purpose: str,
    claim_payload: Mapping[str, Any],
) -> tuple[
    str,
    tuple[dict[str, object], ...],
    dict[str, object],
]:
    """Render admitted prose whose factual leaves have exact source offsets."""

    claim = json.loads(canonical_json(dict(claim_payload)))
    parts: list[str] = []
    bindings: list[dict[str, object]] = []
    length = 0

    def append(value: object) -> None:
        nonlocal length
        rendered = str(value)
        parts.append(rendered)
        length += len(rendered)

    def bind(
        pointer: str,
        value: object,
        *,
        decoder: str = "text",
    ) -> None:
        if value is None:
            rendered = "null"
            decoder = "null"
        elif isinstance(value, bool):
            rendered = "true" if value else "false"
            decoder = "boolean"
        elif isinstance(value, int):
            rendered = str(value)
            decoder = "integer"
        elif isinstance(value, float):
            rendered = json.dumps(value, allow_nan=False)
            decoder = "number"
        else:
            rendered = str(value)
        start = length
        append(rendered)
        bindings.append(
            {
                "json_pointer": pointer,
                "span_start": start,
                "span_end": length,
                "decoder": decoder,
            }
        )

    def bind_nested(pointer: str, value: object) -> None:
        if isinstance(value, Mapping):
            if not value:
                bind(pointer, "{}", decoder="empty_object")
                return
            append("a record where ")
            for index, key in enumerate(sorted(value, key=str)):
                if index:
                    append(", ")
                append(str(key).replace("_", " ") + " is ")
                bind_nested(
                    pointer + "/" + _pointer_part(key),
                    value[key],
                )
            return
        if isinstance(value, list):
            if not value:
                bind(pointer, "[]", decoder="empty_array")
                return
            append("a list containing ")
            for index, item in enumerate(value):
                if index:
                    append(", ")
                bind_nested(f"{pointer}/{index}", item)
            return
        bind(pointer, value)

    if purpose == "identity":
        append("The paper ")
        bind("/title", claim["title"])
        append(" is authored by ")
        for index, author in enumerate(claim["authors"]):
            if index:
                append(" and ")
            bind(f"/authors/{index}", author)
        append(" and was published on ")
        bind("/publication_date", claim["publication_date"])
        append(". ")
        external_ids = claim["external_ids"]
        for index, pair in enumerate(external_ids):
            append("Its ")
            bind(f"/external_ids/{index}/0", pair[0])
            append(" identifier is ")
            bind(f"/external_ids/{index}/1", pair[1])
            append(". ")
        contract: dict[str, object] = {
            "record_id": claim["record_id"],
            "source": claim["source"],
            "dossier_id": claim["dossier_id"],
            "privacy_scope": claim["privacy_scope"],
        }
        if external_ids:
            if claim.get("arxiv_version") is None:
                contract["arxiv_version"] = None
            else:
                append("The retained arXiv version is ")
                bind("/arxiv_version", claim["arxiv_version"])
                append(".")
        else:
            contract["external_ids"] = []
            contract["arxiv_version"] = claim.get("arxiv_version")
        return "".join(parts), tuple(bindings), contract

    if purpose == "lineage":
        append("The paper states that ")
        bind("/observation", claim["observation"])
        append(".")
        return "".join(parts), tuple(bindings), {
            key: claim[key]
            for key in (
                "schema",
                "subject_id",
                "object_id",
                "predicate",
                "direction_policy",
            )
        }

    if purpose == "relation":
        schema = str(claim["schema"])
        if schema == "paper-relation-pair-assertion.v1":
            append("The source reports that ")
            bind("/observation", claim["observation"])
            append(".")
            contract = {
                key: claim[key]
                for key in (
                    "schema",
                    "subject_id",
                    "object_id",
                    "predicate",
                )
            }
            return "".join(parts), tuple(bindings), contract
        append("For this paper, the retained ")
        bind("/feature", claim["feature"])
        append(" values are ")
        for index, value in enumerate(claim["values"]):
            if index:
                append(", ")
            bind_nested(f"/values/{index}", value)
        append(".")
        return "".join(parts), tuple(bindings), {
            "schema": schema,
            "paper_id": claim["paper_id"],
            "predicate": claim["predicate"],
        }

    if purpose == "method_anatomy":
        append("The method section says: ")
        bind("/text", claim["text"])
        append(". ")
        annotations = dict(claim["annotations"])
        for key in sorted(annotations):
            values = (
                annotations[key]
                if isinstance(annotations[key], list)
                else [annotations[key]]
            )
            append("It further describes ")
            for index, value in enumerate(values):
                if index:
                    append(" and ")
                pointer = f"/annotations/{_pointer_part(key)}"
                if isinstance(annotations[key], list):
                    pointer += f"/{index}"
                bind(pointer, value)
            append(". ")
        return "".join(parts), tuple(bindings), {
            "chunk_id": claim["chunk_id"],
            "paper_id": claim["paper_id"],
            "component_type": claim["component_type"],
            "chunk_index": claim["chunk_index"],
            "annotations": {},
        }

    if purpose == "novelty":
        append("The comparison concludes that ")
        bind("/assertion", claim["assertion"])
        append(".")
        return "".join(parts), tuple(bindings), {
            key: claim[key]
            for key in (
                "schema",
                "focal_paper_id",
                "comparison_paper_id",
                "component_type",
                "basis",
            )
        }

    if purpose == "opportunity":
        if (
            claim.get("schema")
            == "paper-opportunity-structural-source.v1"
        ):
            append("The source records a structural opportunity signal: ")
            bind_nested("/structural_input", claim["structural_input"])
            append(".")
            return "".join(parts), tuple(bindings), {
                key: claim[key]
                for key in ("schema", "assertion_type", "source_kind")
            }
        append("The source records that ")
        bind("/observation", claim["observation"])
        append(".")
        return "".join(parts), tuple(bindings), {
            key: claim[key]
            for key in ("schema", "assertion_type", "source_kind")
        }

    raise ValueError(f"unsupported fixture source purpose: {purpose}")


class AuthorityHarness:
    """Real SQLite authority fixture shared by Paper Atlas integrity tests."""

    def __init__(
        self,
        *,
        invocation_journal: GovernedInvocationJournal | None = None,
    ) -> None:
        self._journal_directory: tempfile.TemporaryDirectory[str] | None = None
        if invocation_journal is None:
            self._journal_directory = tempfile.TemporaryDirectory(
                prefix="paper-atlas-authority-test-"
            )
            invocation_journal = GovernedInvocationJournal(
                (
                    f"{self._journal_directory.name}/"
                    "invocations.jsonl"
                ),
                b"paper-atlas-test-journal-integrity-key",
            )
        self.invocation_journal = invocation_journal
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        apply_migrations(self.connection)
        self.connection.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority,
               privacy_scope, primary_topic_id, version, created_at,
               updated_at, raw_json)
            VALUES
              ('dossier-paper', 'dossier-paper', 'Paper dossier',
               'Authority tests', 'investigating', 'researching', 'p0',
               'public', NULL, 1, '2026-07-10T00:00:00Z',
               '2026-07-10T00:00:00Z', '{}')
            """
        )
        self.connection.commit()
        self.authority = RepositoryPaperAuthority(
            self.connection,
            dialect="sqlite",
            issuer_id="paper-atlas-test-authority",
            signing_key=b"paper-atlas-test-authority-key",
            invocation_journal=invocation_journal,
        )
        self._position = 0

    def close(self) -> None:
        self.connection.close()
        if self._journal_directory is not None:
            self._journal_directory.cleanup()

    def issue(
        self,
        receipt_id: str,
        *,
        purpose: str,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        claim_payload: Mapping[str, Any],
        canonical_work_id: str | None = None,
    ):
        self._position += 1
        suffix = hashlib.sha256(receipt_id.encode("utf-8")).hexdigest()[:20]
        document_id = f"document-{suffix}"
        chunk_id = (
            object_id
            if purpose == "method_anatomy"
            else f"chunk-{suffix}"
        )
        source_evidence_id = f"source-{receipt_id}"
        (
            source_span,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose=purpose,
            claim_payload=claim_payload,
        )
        now = f"2026-07-10T00:00:{self._position:02d}Z"
        self.connection.execute(
            """
            INSERT INTO source_documents
              (id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, raw_json, created_at,
               updated_at)
            VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                    'fixture', '{}', ?, ?)
            """,
            (
                document_id,
                f"https://example.test/{suffix}",
                receipt_id,
                now,
                now,
            ),
        )
        self.connection.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text,
               char_count, content_hash, raw_json, created_at)
            VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
            """,
            (
                chunk_id,
                document_id,
                source_span,
                len(source_span),
                content_sha256(source_span),
                now,
            ),
        )
        self.connection.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type,
               claim_type, confidence, privacy_scope, position, added_at,
               raw_json)
            VALUES (?, 'dossier-paper', ?, 'document', 'source_document', ?,
                    ?, ?, 'supports', 'fact', 1.0, 'public', ?, ?, '{}')
            """,
            (
                f"dossier-evidence-{suffix}",
                source_evidence_id,
                document_id,
                document_id,
                chunk_id,
                self._position,
                now,
            ),
        )
        self.connection.commit()
        admit_source_as_original(
            self,
            source_evidence_id=source_evidence_id,
        )
        extraction_id = f"extraction-{suffix}"
        self.authority.register_source_extraction(
            extraction_id=extraction_id,
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose=purpose,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            source_evidence_id=source_evidence_id,
            span_start=0,
            span_end=len(source_span),
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        return self.authority.issue_source_receipt(
            receipt_id=receipt_id,
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose=purpose,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            source_evidence_id=source_evidence_id,
            extraction_id=extraction_id,
            canonical_work_id=canonical_work_id,
        )

    def canonical_paper(self, label: str) -> str:
        record_id = f"record-{label}"
        evidence_id = f"identity-{label}"
        record = {
            "record_id": record_id,
            "source": "fixture",
            "title": f"Paper {label}",
            "authors": ["Ada Example"],
            "publication_date": "2024-01-01",
            "external_ids": {
                "doi": f"10.5555/{label.casefold().replace('_', '-')}"
            },
            "evidence_ids": [evidence_id],
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        }
        self.issue(
            evidence_id,
            purpose="identity",
            kind="paper_record",
            subject_id=record_id,
            object_id=record_id,
            predicate="paper_identity",
            claim_payload=paper_identity_claim_payload(record),
        )
        result = PaperIdentityResolver(
            authority=self.authority
        ).resolve((record,), evidence=self.authority)
        return result.canonical_papers[0].paper_id


def _issue_public_source_fixture(
    authority: RepositoryPaperAuthority,
    *,
    receipt_id: str,
    dossier_id: str,
    privacy_scope: str,
    purpose: str,
    kind: str,
    subject_id: str,
    object_id: str,
    predicate: str,
    claim_payload: Mapping[str, Any],
    canonical_source_id: object,
    canonical_work_id: object,
    direction_policy: object,
) -> None:
    if authority.dialect != "sqlite":
        raise RuntimeError(
            "public source fixture materialization currently requires SQLite"
        )
    suffix = hashlib.sha256(receipt_id.encode("utf-8")).hexdigest()[:24]
    document_id = f"fixture-document-{suffix}"
    chunk_id = f"fixture-chunk-{suffix}"
    source_evidence_id = f"fixture-source-{suffix}"
    extraction_id = f"fixture-extraction-{suffix}"
    source_text, source_bindings, extraction_contract = genuine_source_claim(
        purpose=purpose,
        claim_payload=claim_payload,
    )
    now = "2026-07-27T00:00:00Z"
    with authority._transaction() as executor:
        executor.execute(
            """
            INSERT OR IGNORE INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority,
               privacy_scope, primary_topic_id, version, created_at,
               updated_at, raw_json)
            VALUES (?, ?, ?, 'Test authority fixture', 'investigating',
                    'researching', 'p0', ?, NULL, 1, ?, ?, '{}')
            """,
            (
                dossier_id,
                dossier_id,
                f"Fixture {dossier_id}",
                privacy_scope,
                now,
                now,
            ),
        )
        executor.execute(
            """
            INSERT INTO source_documents
              (id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, raw_json, created_at,
               updated_at)
            VALUES (?, ?, ?, 'paper', ?, 'private_review_required',
                    'fixture-genuine-prose', '{}', ?, ?)
            """,
            (
                document_id,
                f"https://example.test/source/{suffix}",
                f"Admitted source for {receipt_id}",
                privacy_scope,
                now,
                now,
            ),
        )
        executor.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text,
               char_count, content_hash, raw_json, created_at)
            VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
            """,
            (
                chunk_id,
                document_id,
                source_text,
                len(source_text),
                content_sha256(source_text),
                now,
            ),
        )
        executor.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type,
               claim_type, confidence, privacy_scope, position, added_at,
               raw_json)
            VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?,
                    'supports', 'fact', 1.0, ?, 0, ?, '{}')
            """,
            (
                f"fixture-dossier-evidence-{suffix}",
                dossier_id,
                source_evidence_id,
                document_id,
                document_id,
                chunk_id,
                privacy_scope,
                now,
            ),
        )
        _admit_source_as_original(
            executor,
            source_evidence_id=source_evidence_id,
            dossier_id=dossier_id,
            commit=False,
        )
    authority.register_source_extraction(
        extraction_id=extraction_id,
        dossier_id=dossier_id,
        privacy_scope=privacy_scope,
        purpose=purpose,  # type: ignore[arg-type]
        kind=kind,
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        source_evidence_id=source_evidence_id,
        span_start=0,
        span_end=len(source_text),
        source_bindings=source_bindings,
        extraction_contract=extraction_contract,
    )
    authority.issue_source_receipt(
        receipt_id=receipt_id,
        dossier_id=dossier_id,
        privacy_scope=privacy_scope,
        purpose=purpose,  # type: ignore[arg-type]
        kind=kind,
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        source_evidence_id=source_evidence_id,
        extraction_id=extraction_id,
        canonical_source_id=(
            str(canonical_source_id)
            if canonical_source_id
            else None
        ),
        canonical_work_id=(
            str(canonical_work_id)
            if canonical_work_id
            else None
        ),
        direction_policy=(
            str(direction_policy)
            if direction_policy
            else None
        ),
    )


def store_test_receipts(
    authority: RepositoryPaperAuthority,
    receipts: Iterable[Mapping[str, object]],
) -> None:
    """Store signed fixture receipts in a real migrated test repository.

    Valid factual fixtures use the public admitted-source APIs. Private row
    insertion is limited to deliberately invalid, unauthorized counterexamples.
    """

    materialized = tuple(dict(item) for item in receipts)
    receipt_ids = [
        str(item.get("id") or "").strip()
        for item in materialized
    ]
    duplicates = sorted(
        receipt_id
        for receipt_id in set(receipt_ids)
        if receipt_id and receipt_ids.count(receipt_id) > 1
    )
    if duplicates:
        raise ValueError("duplicate evidence id: " + ", ".join(duplicates))

    for raw_receipt in materialized:
        raw = dict(raw_receipt)
        receipt_id = str(raw.get("id") or "").strip()
        if not receipt_id:
            raise ValueError("test receipt id is required")
        if authority.get_receipt(receipt_id) is not None:
            continue
        dossier_id = str(raw.get("dossier_id") or "dossier-paper").strip()
        privacy_scope = str(raw.get("privacy_scope") or "public").strip()
        with authority._transaction() as executor:
            if authority.dialect == "sqlite":
                executor.execute(
                    """
                    INSERT OR IGNORE INTO research_dossiers
                      (id, slug, title, thesis, status, maturity, priority,
                       privacy_scope, primary_topic_id, version, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, 'Test authority fixture', 'investigating',
                            'researching', 'p0', ?, NULL, 1, ?, ?, '{}')
                    """,
                    (
                        dossier_id,
                        dossier_id,
                        f"Fixture {dossier_id}",
                        privacy_scope,
                        "2026-07-27T00:00:00Z",
                        "2026-07-27T00:00:00Z",
                    ),
                )
            else:  # pragma: no cover - SQLite fixtures are the default
                executor.execute(
                    """
                    INSERT INTO research_dossiers
                      (id, slug, title, thesis, status, maturity, priority,
                       privacy_scope, primary_topic_id, version, created_at,
                       updated_at, raw_json)
                    VALUES (%s, %s, %s, 'Test authority fixture',
                            'investigating', 'researching', 'p0', %s, NULL, 1,
                            %s, %s, '{}')
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        dossier_id,
                        dossier_id,
                        f"Fixture {dossier_id}",
                        privacy_scope,
                        "2026-07-27T00:00:00Z",
                        "2026-07-27T00:00:00Z",
                    ),
                )
        authorization_scope = str(
            raw.get("authorization_scope") or raw.get("purpose") or ""
        ).strip()
        purpose = str(raw.get("purpose") or authorization_scope).strip()
        if purpose == "both":
            purpose = "identity"
        claim_payload = dict(raw.get("claim_payload") or {})
        if purpose == "lineage" and not claim_payload:
            predicate = str(raw.get("predicate") or "").strip()
            direction_policy = str(
                raw.get("direction_policy") or ""
            ).strip()
            if direction_policy == "retroactive_method_dependency":
                source_direction_policy = (
                    "author_statement"
                    if predicate == "method_dependency"
                    else ""
                )
            elif direction_policy:
                source_direction_policy = direction_policy
            else:
                source_direction_policy = ""
            if not source_direction_policy:
                source_direction_policy = {
                    "author_stated_follow_up": "author_statement",
                    "cites": "citation_direction",
                    "extends": "chronology",
                    "method_dependency": "method_dependency",
                    "replicates": "chronology",
                }.get(predicate, "chronology")
            try:
                claim_payload = lineage_source_assertion_payload(
                    subject_id=raw.get("subject_id"),
                    object_id=raw.get("object_id"),
                    predicate=predicate,
                    direction_policy=source_direction_policy,
                    observation=raw.get("source_span"),
                )
            except ValueError:
                claim_payload = {
                    "schema": "paper-lineage-source-assertion.v1",
                    "subject_id": str(raw.get("subject_id") or ""),
                    "object_id": str(raw.get("object_id") or ""),
                    "predicate": predicate,
                    "direction_policy": source_direction_policy,
                    "observation": str(raw.get("source_span") or ""),
                }
        claim_sha256 = (
            str(raw.get("claim_sha256") or "")
            if "claim_sha256" in raw
            else "0" * 64
        )
        claim_payload_sha256 = (
            str(raw.get("claim_payload_sha256") or "")
            if "claim_payload_sha256" in raw
            else (
                content_sha256(claim_payload)
                if purpose == "lineage" and claim_payload
                else claim_sha256
            )
        )
        expected_payload_sha256 = (
            content_sha256(claim_payload)
            if claim_payload
            else ""
        )
        supplied_hashes_are_valid = (
            bool(expected_payload_sha256)
            and claim_sha256 == expected_payload_sha256
            and (
                "claim_payload_sha256" not in raw
                or claim_payload_sha256 == expected_payload_sha256
            )
        )
        if (
            raw.get("authorized") is True
            and authorization_scope in {purpose, "both"}
            and str(raw.get("source_span") or "").strip()
            and supplied_hashes_are_valid
        ):
            try:
                _issue_public_source_fixture(
                    authority,
                    receipt_id=receipt_id,
                    dossier_id=dossier_id,
                    privacy_scope=privacy_scope,
                    purpose=purpose,
                    kind=str(raw.get("kind") or "document_chunk"),
                    subject_id=str(raw.get("subject_id") or ""),
                    object_id=str(raw.get("object_id") or ""),
                    predicate=str(raw.get("predicate") or ""),
                    claim_payload=claim_payload,
                    canonical_source_id=raw.get("canonical_source_id"),
                    canonical_work_id=raw.get("canonical_work_id"),
                    direction_policy=raw.get("direction_policy"),
                )
                continue
            except (
                EvidenceAuthorityIntegrityError,
                ValueError,
            ):
                pass
        body = {
            "id": receipt_id,
            "receipt_type": "generic_derived",
            "transform_id": None,
            "issuer_id": authority.issuer_id,
            "issued_at": str(
                raw.get("issued_at") or "2026-07-27T00:00:00Z"
            ),
            "dossier_id": dossier_id,
            "privacy_scope": privacy_scope,
            "kind": str(raw.get("kind") or "document_chunk"),
            "authorized": False,
            "authorization_scope": authorization_scope,
            "purpose": purpose,
            "subject_id": str(raw.get("subject_id") or ""),
            "object_id": str(raw.get("object_id") or ""),
            "predicate": str(raw.get("predicate") or ""),
            "source_span": str(raw.get("source_span") or ""),
            "extraction_id": raw.get("extraction_id"),
            "source_evidence_id": raw.get("source_evidence_id"),
            "source_document_id": raw.get("source_document_id"),
            "document_chunk_id": raw.get("document_chunk_id"),
            "source_content_sha256": str(
                raw.get("source_content_sha256")
                or content_sha256({"fixture_receipt_id": receipt_id})
            ),
            "input_receipt_ids": tuple(raw.get("input_receipt_ids") or ()),
            "claim_payload": claim_payload,
            "claim_payload_sha256": claim_payload_sha256,
            "claim_sha256": claim_sha256,
            "canonical_source_id": raw.get("canonical_source_id"),
            "canonical_work_id": raw.get("canonical_work_id"),
            "direction_policy": raw.get("direction_policy"),
        }
        receipt = authority._signed_evidence(body)
        assert isinstance(receipt, EvidenceReceipt)
        with authority._transaction() as executor:
            authority._store_receipt(executor, receipt)


def method_claim(raw: Mapping[str, object]) -> dict[str, object]:
    annotations: dict[str, object] = {}
    for key in (
        "section",
        "author_claim",
        "combines_components",
        "component_parts",
    ):
        value = raw.get(key)
        if isinstance(value, (list, tuple, set, frozenset)):
            values = tuple(
                sorted({str(item).strip() for item in value if str(item).strip()})
            )
        else:
            values = (str(value).strip(),) if str(value or "").strip() else ()
        if values:
            annotations[key] = values[0] if len(values) == 1 else list(values)
    return {
        "chunk_id": str(raw.get("id") or "").strip(),
        "paper_id": str(raw.get("paper_id") or "").strip(),
        "component_type": str(
            raw.get("component_type") or raw.get("component") or ""
        ).strip(),
        "chunk_index": int(raw.get("chunk_index", 0)),
        "text": str(raw.get("text") or "").strip(),
        "annotations": annotations,
    }


def issue_method_chunks(
    harness: AuthorityHarness,
    chunks: Iterable[Mapping[str, object]],
) -> None:
    for chunk in chunks:
        chunk_id = str(chunk.get("id") or "").strip()
        paper_id = str(chunk.get("paper_id") or "").strip()
        if not chunk_id or not paper_id:
            continue
        harness.issue(
            chunk_id,
            purpose="method_anatomy",
            kind=str(chunk.get("kind") or "document_chunk"),
            subject_id=paper_id,
            object_id=chunk_id,
            predicate="method_component",
            claim_payload=method_claim(chunk),
        )


def issue_neighbor_relation(
    harness: AuthorityHarness,
    *,
    focal_id: str,
    neighbor_id: str,
    receipt_id: str = "novelty-neighbor-relation",
) -> str:
    inputs = {
        "similarity": 0.91,
        "similarity_model": "fixture-v1",
    }
    sources = tuple(
        harness.issue(
            f"{receipt_id}-source-{label}",
            purpose="relation",
            kind="semantic_feature_record",
            subject_id=paper_id,
            object_id=paper_id,
            predicate="semantic_neighbor",
            claim_payload=relation_endpoint_input_payload(
                paper_id=paper_id,
                predicate="semantic_neighbor",
                feature="semantic_similarity",
                values=["fixture-v1", 0.91],
            ),
        )
        for label, paper_id in (
            ("focal", focal_id),
            ("neighbor", neighbor_id),
        )
    )
    evidence_ids = [source.id for source in sources]
    receipt = harness.authority.issue_relation_computation_receipt(
        dossier_id="dossier-paper",
        privacy_scope="public",
        subject_id=focal_id,
        object_id=neighbor_id,
        predicate="semantic_neighbor",
        input_receipt_ids=evidence_ids,
        claim_payload={
            "source_id": focal_id,
            "target_id": neighbor_id,
            "relation": "semantic_neighbor",
            "claim_type": "computed_relation",
            "status": "accepted",
            "score": 0.91,
            "confidence": 0.91,
            "evidence_ids": evidence_ids,
            "discovery_method": "fixture",
            "algorithm_version": "fixture-v1",
            "inputs": inputs,
            "inputs_sha256": content_sha256(inputs),
            "source_node_type": "paper",
            "target_node_type": "paper",
            "blockers": [],
        },
        algorithm_version="fixture-v1",
    )
    return receipt.id


def opportunity_claim(raw: Mapping[str, object]) -> dict[str, object]:
    source_kind = str(raw.get("source_kind") or "").strip()
    observation = str(
        raw.get("source_observation")
        or raw.get("observation")
        or f"The stored source records a {source_kind} structural signal."
    ).strip()
    return opportunity_source_observation_payload(
        {
            "source_kind": source_kind,
            "source_observation": observation,
        }
    )


def model_invocation_provenance(
    label: str,
    *,
    harness: AuthorityHarness | None = None,
    raw: Mapping[str, object] | None = None,
    as_of: dt.datetime | None = None,
    dossier_id: str = "dossier-paper",
    privacy_scope: str = "public",
) -> dict[str, object]:
    if harness is not None and raw is not None and as_of is not None:
        if as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        preview_raw = dict(raw)
        preview_raw.pop("generation_provenance", None)
        preview = OpportunityAnalyzer().normalize_opportunity(
            preview_raw,
            evidence=[],
            dossier_id=dossier_id,
            privacy_scope=privacy_scope,
            as_of=as_of,
        )
        generated_design = opportunity_generated_design(preview)
        generated_design_sha256 = content_sha256(generated_design)
        evidence_ids = tuple(
            sorted(
                {
                    str(item).strip()
                    for item in raw.get("evidence_ids") or ()  # type: ignore[union-attr]
                    if str(item).strip()
                }
            )
        )
        suffix = content_sha256(
            {
                "label": label,
                "generated_design_sha256": generated_design_sha256,
                "evidence_ids": evidence_ids,
            }
        )[:20]
        normalized_as_of = as_of.astimezone(dt.UTC)
        context_created_at = (
            normalized_as_of - dt.timedelta(minutes=2)
        )
        issued_at = normalized_as_of - dt.timedelta(minutes=1)
        expires_at = normalized_as_of + dt.timedelta(hours=1)
        permit = harness.invocation_journal.issue_permit(
            permit_id=f"paper-atlas-test-permit-{suffix}",
            stage="paper_atlas_opportunity_generation",
            dossier_id=dossier_id,
            snapshot_id=f"paper-atlas-test-snapshot-{suffix}",
            snapshot_sha256=content_sha256(
                {"snapshot": label, "evidence_ids": evidence_ids}
            ),
            context_id=f"paper-atlas-test-context-{suffix}",
            context_receipt_sha256=content_sha256(
                {"context": label}
            ),
            evidence_ids=evidence_ids,
            provider="paper-atlas-test-provider",
            model="paper-atlas-test-model",
            capability_contract_sha256=(
                PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
            ),
            config_revision="paper-atlas-test-config-v1",
            candidate_sha256=generated_design_sha256,
            context_created_at=context_created_at.isoformat(),
            issued_at=issued_at.isoformat(),
            expires_at=expires_at.isoformat(),
            gateway_id="paper-atlas-test-gateway",
        )
        harness.invocation_journal.record_gateway_receipt(
            permit,
            receipt_id=f"paper-atlas-test-journal-receipt-{suffix}",
            model_call_id=f"paper-atlas-test-model-call-{suffix}",
            status="completed",
            fallback_used=False,
            critic_status="not_required",
            candidate_sha256=generated_design_sha256,
            created_at=normalized_as_of.isoformat(),
        )
        return harness.authority.register_model_invocation_receipt(
            journal_receipt_id=(
                f"paper-atlas-test-journal-receipt-{suffix}"
            ),
            retained_response={"generated_design": generated_design},
            input_receipt_ids=evidence_ids,
        )
    body = {
        "schema": "paper-model-invocation-receipt.v1",
        "provider": "paper-atlas-test-provider",
        "model_id": "paper-atlas-test-model",
        "invocation_id": label,
        "prompt_sha256": content_sha256({"prompt": label}),
        "config_sha256": content_sha256(
            {"temperature": 0, "seed": 27}
        ),
        "response_sha256": content_sha256({"response": label}),
    }
    return {
        **body,
        "invocation_receipt_sha256": content_sha256(body),
    }


__all__ = [
    "AuthorityHarness",
    "issue_method_chunks",
    "issue_neighbor_relation",
    "method_claim",
    "model_invocation_provenance",
    "opportunity_claim",
    "raw_source_claim",
    "store_test_receipts",
]
