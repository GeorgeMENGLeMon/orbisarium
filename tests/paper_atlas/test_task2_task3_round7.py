from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.paper_atlas.authority import (
    PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256,
    RepositoryPaperAuthority,
)
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import canonical_json, content_sha256
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_generated_design,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasRepository,
    _AuthorityBindingSeal,
)
from getinfo.storage.migration_runner import apply_migrations
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    admit_source_as_original,
    genuine_source_claim,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _seed_source(
    harness: AuthorityHarness,
    *,
    source_evidence_id: str,
    chunk_id: str,
    text: str,
    admitted: bool = True,
) -> None:
    suffix = source_evidence_id.replace("/", "-")
    document_id = f"round7-document-{suffix}"
    now = "2026-07-27T13:00:00Z"
    harness.connection.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'round7-raw-source-fixture', '{}', ?, ?)
        """,
        (
            document_id,
            f"https://example.test/round7/{suffix}",
            source_evidence_id,
            now,
            now,
        ),
    )
    harness.connection.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            chunk_id,
            document_id,
            text,
            len(text),
            content_sha256(text),
            now,
        ),
    )
    harness.connection.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, 'dossier-paper', ?, 'document', 'source_document', ?, ?, ?,
                'supports', 'fact', 1.0, 'public', 0, ?, '{}')
        """,
        (
            f"round7-dossier-evidence-{suffix}",
            source_evidence_id,
            document_id,
            document_id,
            chunk_id,
            now,
        ),
    )
    harness.connection.commit()
    if admitted:
        admit_source_as_original(
            harness,
            source_evidence_id=source_evidence_id,
        )


def _pointer_part(value: object) -> str:
    return str(value).replace("~", "~0").replace("/", "~1")


def _raw_source_claim(
    claim: Mapping[str, object],
) -> tuple[str, tuple[dict[str, object], ...]]:
    parts: list[str] = []
    bindings: list[dict[str, object]] = []
    length = 0

    def append(value: str) -> None:
        nonlocal length
        parts.append(value)
        length += len(value)

    def emit(value: object, pointer: str) -> None:
        if isinstance(value, Mapping):
            for key in sorted(value, key=str):
                emit(
                    value[key],
                    pointer + "/" + _pointer_part(key),
                )
            return
        if isinstance(value, (list, tuple)):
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
    emit(dict(claim), "")
    return "".join(parts), tuple(bindings)


def _canonical_json_claim_bindings(
    claim: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    bindings: list[dict[str, object]] = []
    length = 0

    def append(value: str) -> None:
        nonlocal length
        length += len(value)

    def emit(value: object, pointer: str) -> None:
        if isinstance(value, Mapping):
            append("{")
            for index, key in enumerate(sorted(value, key=str)):
                if index:
                    append(",")
                append(
                    json.dumps(
                        str(key),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                )
                append(":")
                emit(
                    value[key],
                    pointer + "/" + _pointer_part(key),
                )
            append("}")
            return
        if isinstance(value, (list, tuple)):
            append("[")
            for index, item in enumerate(value):
                if index:
                    append(",")
                emit(item, pointer + f"/{index}")
            append("]")
            return
        token = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        start = length
        append(token)
        bindings.append(
            {
                "json_pointer": pointer,
                "span_start": start,
                "span_end": length,
                "decoder": "json_scalar",
            }
        )

    emit(dict(claim), "")
    return tuple(bindings)


def _register_raw_claim(
    harness: AuthorityHarness,
    *,
    label: str,
    purpose: str,
    claim: Mapping[str, object],
    subject_id: str,
    object_id: str,
    predicate: str,
    kind: str = "document_chunk",
):
    source_evidence_id = f"source-round7-{label}"
    chunk_id = (
        object_id
        if purpose == "method_anatomy"
        else f"chunk-round7-{label}"
    )
    source_text, bindings = _raw_source_claim(claim)
    _seed_source(
        harness,
        source_evidence_id=source_evidence_id,
        chunk_id=chunk_id,
        text=source_text,
    )
    extraction_id = f"extraction-round7-{label}"
    harness.authority.register_source_extraction(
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
        span_end=len(source_text),
        source_bindings=bindings,
    )
    return harness.authority.issue_source_receipt(
        receipt_id=f"receipt-round7-{label}",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose=purpose,
        kind=kind,
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        source_evidence_id=source_evidence_id,
        extraction_id=extraction_id,
    )


def test_round6_canonical_json_wrapper_cannot_notarize_false_method_claim() -> None:
    paper_text = "The model uses a two-layer transformer encoder."
    false_annotation = "We prove causal world-model optimality."
    chunk_id = "chunk-round7-wrapper"
    claim = {
        "chunk_id": chunk_id,
        "paper_id": "paper-a",
        "component_type": "architecture",
        "chunk_index": 0,
        "text": paper_text,
        "annotations": {
            "section": "Method",
            "author_claim": false_annotation,
        },
    }
    serialized_wrapper = canonical_json(claim)
    assert false_annotation not in paper_text
    assert false_annotation in serialized_wrapper
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="source-round7-wrapper",
            chunk_id=chunk_id,
            text=serialized_wrapper,
            admitted=False,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="admitted immutable original source",
        ):
            harness.authority.register_source_extraction(
                extraction_id="extraction-round7-wrapper",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id=chunk_id,
                predicate="method_component",
                source_evidence_id="source-round7-wrapper",
                span_start=0,
                span_end=len(serialized_wrapper),
                source_bindings=_canonical_json_claim_bindings(claim),
            )
    finally:
        harness.close()


@pytest.mark.parametrize(
    (
        "purpose",
        "label",
        "claim",
        "subject_id",
        "object_id",
        "predicate",
    ),
    (
        (
            "method_anatomy",
            "method-contract",
            {
                "chunk_id": "method-object",
                "paper_id": "paper-a",
                "component_type": "architecture",
                "chunk_index": 0,
                "text": "The model uses a two-layer transformer encoder.",
                "annotations": {
                    "section": "Method",
                    "author_claim": (
                        "We use a two-layer transformer encoder."
                    ),
                    "component_parts": [
                        "token embedding",
                        "transformer encoder",
                    ],
                },
            },
            "paper-a",
            "method-object",
            "method_component",
        ),
        (
            "lineage",
            "lineage-contract",
            {
                "schema": "paper-lineage-source-assertion.v1",
                "subject_id": "paper-a",
                "object_id": "paper-b",
                "predicate": "cites",
                "direction_policy": "citation_direction",
                "observation": "Paper A cites Paper B.",
            },
            "paper-a",
            "paper-b",
            "cites",
        ),
        (
            "relation",
            "relation-contract",
            {
                "schema": "paper-relation-pair-assertion.v1",
                "subject_id": "paper-a",
                "object_id": "paper-b",
                "predicate": "replicates",
                "observation": "Paper A explicitly replicates Paper B.",
            },
            "paper-a",
            "paper-b",
            "replicates",
        ),
        (
            "novelty",
            "novelty-contract",
            {
                "schema": "paper-novelty-source-assertion.v1",
                "focal_paper_id": "paper-a",
                "comparison_paper_id": "paper-b",
                "component_type": "architecture",
                "basis": "author_statement",
                "assertion": "Paper A introduces verifier feedback.",
            },
            "paper-a",
            "paper-b",
            "novelty_delta",
        ),
        (
            "opportunity",
            "opportunity-contract",
            {
                "schema": "paper-opportunity-source-observation.v2",
                "assertion_type": "source_observation",
                "source_kind": "missing_ablation",
                "observation": (
                    "The evaluation reports the planner and verifier only."
                ),
            },
            "paper-a",
            "opportunity-a",
            "missing_ablation",
        ),
    ),
)
def test_raw_source_extraction_has_purpose_specific_contracts(
    purpose: str,
    label: str,
    claim: Mapping[str, object],
    subject_id: str,
    object_id: str,
    predicate: str,
) -> None:
    harness = AuthorityHarness()
    try:
        receipt = _register_raw_claim(
            harness,
            label=label,
            purpose=purpose,
            claim=claim,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
        )

        assert dict(receipt.claim_payload) == dict(claim)
        row = harness.connection.execute(
            """
            SELECT source_chunk_version_id, claim_bindings_json
            FROM paper_source_extractions
            WHERE extraction_id = ?
            """,
            (f"extraction-round7-{label}",),
        ).fetchone()
        assert row is not None
        bindings = json.loads(row["claim_bindings_json"])
        assert bindings
        for binding in bindings:
            assert binding["binding_kind"] == "raw_source_offset"
            assert (
                binding["source_chunk_version_id"]
                == row["source_chunk_version_id"]
            )
            assert binding["source_content_sha256"]
            assert binding["span_end"] > binding["span_start"]
    finally:
        harness.close()


def test_method_contract_rejects_missing_raw_binding_for_required_text() -> None:
    claim = {
        "chunk_id": "method-missing-object",
        "paper_id": "paper-a",
        "component_type": "architecture",
        "chunk_index": 0,
        "text": "The model uses a two-layer transformer encoder.",
        "annotations": {"section": "Method"},
    }
    source_text, bindings = _raw_source_claim(claim)
    bindings_without_text = tuple(
        item
        for item in bindings
        if item["json_pointer"] != "/text"
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="source-round7-missing-binding",
            chunk_id="method-missing-object",
            text=source_text,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="method source extraction schema or binding mismatch",
        ):
            harness.authority.register_source_extraction(
                extraction_id="extraction-round7-missing-binding",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="method-missing-object",
                predicate="method_component",
                source_evidence_id="source-round7-missing-binding",
                span_start=0,
                span_end=len(source_text),
                source_bindings=bindings_without_text,
            )
    finally:
        harness.close()


def test_round6_unrelated_deterministic_transform_is_rejected_before_receipt() -> None:
    as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
    unrelated_signal = {
        "signal_id": "round7-unrelated-structural-signal",
        "source_kind": "dataset_gap",
        "subject": "unrelated retrieval corpus",
        "gap": "the retrieval corpus excludes multilingual documents",
        "baseline": "English-only retrieval corpus",
        "candidate": "multilingual retrieval corpus",
        "metric": "multilingual recall rate",
        "metric_id": "multilingual_recall_rate",
        "mechanism_id": "cross_language_retrieval_coverage",
        "decision_threshold": "at least 4 percentage points",
        "threshold": {
            "value": 4,
            "unit": "percentage_points",
            "expected_operator": ">=",
            "disconfirming_operator": "<",
        },
        "mechanism_probe": {
            "mechanism": "cross_language_retrieval_coverage",
            "measurement": "relevant multilingual documents retrieved",
        },
        "data": "300 multilingual retrieval queries",
        "code": "seeded multilingual retrieval harness",
        "compute_estimate": "under 5 GPU-hours",
        "evidence_ids": ["unrelated-source"],
        "failure_modes": ["translation leakage"],
        "expires_at": "2027-01-01T00:00:00Z",
    }
    unrelated_provenance = (
        OpportunityAnalyzer._deterministic_structural_provenance(
            unrelated_signal,
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )
    )
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    source_receipt_id = "receipt-round7-opportunity-transform-source"
    raw = {
        **fixture["opportunity"],
        "evidence_ids": [source_receipt_id],
        "generation_provenance": unrelated_provenance,
    }
    source_claim = {
        "schema": "paper-opportunity-source-observation.v2",
        "assertion_type": "source_observation",
        "source_kind": raw["source_kind"],
        "observation": (
            "The compared papers report verifier-guided and likelihood-only "
            "search configurations."
        ),
    }
    harness = AuthorityHarness()
    try:
        _register_raw_claim(
            harness,
            label="opportunity-transform-source",
            purpose="opportunity",
            claim=source_claim,
            subject_id="paper-focus",
            object_id=str(raw["opportunity_id"]),
            predicate=str(raw["source_kind"]),
        )
        result = OpportunityAnalyzer(
            authority=harness.authority,
            algorithm_version="paper-opportunity-round7",
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )

        accepted_design = opportunity_generated_design(result)
        replayed_unrelated_design = OpportunityAnalyzer.replay_derivation(
            unrelated_provenance
        )
        assert replayed_unrelated_design != accepted_design
        assert unrelated_provenance["transform_output_sha256"] != (
            content_sha256(accepted_design)
        )
        assert result.status == "rejected"
        assert "generation_provenance_output_mismatch" in result.blockers
        assert result.authority_receipt_id is None
    finally:
        harness.close()


def test_round6_executor_receipt_verification_rechecks_persisted_uuid() -> None:
    harness = AuthorityHarness()
    try:
        receipt = _register_raw_claim(
            harness,
            label="executor-uuid",
            purpose="relation",
            claim={
                "schema": "paper-relation-pair-assertion.v1",
                "subject_id": "paper-a",
                "object_id": "paper-b",
                "predicate": "replicates",
                "observation": "Paper A explicitly replicates Paper B.",
            },
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
        )
        row = harness.connection.execute(
            """
            SELECT *
            FROM paper_authority_receipts
            WHERE id = ?
            """,
            (receipt.id,),
        ).fetchone()
        assert row is not None
        harness.connection.execute(
            """
            UPDATE paper_atlas_repository_identity
            SET repository_uuid = ?
            WHERE namespace = 'getinformation.paper-atlas'
            """,
            (str(uuid.uuid4()),),
        )
        harness.connection.commit()

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="repository namespace binding",
        ):
            harness.authority.verify_stored_receipt_row(
                dict(row),
                executor=harness.connection,
            )
    finally:
        harness.close()


def test_round6_authority_attestation_and_instance_seal_swap_is_rejected() -> None:
    harness = AuthorityHarness()
    try:
        replacement = RepositoryPaperAuthority(
            harness.connection,
            dialect="sqlite",
            issuer_id="round7-second-authority",
            signing_key=b"round7-second-authority-key",
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )
        replacement_attestation = replacement.repository_attestation
        forged_instance_seal = _AuthorityBindingSeal(
            authority_object_id=id(replacement),
            authority_instance_id=(
                replacement_attestation.authority_instance_id
            ),
            repository_uuid=replacement_attestation.repository_uuid,
            repository_binding_sha256=(
                replacement_attestation.repository_binding_sha256
            ),
            attestation_sha256=replacement_attestation.attestation_sha256,
            signature_sha256=replacement_attestation.signature_sha256,
        )

        object.__setattr__(repository, "_authority", replacement)
        object.__setattr__(
            repository,
            "_authority_attestation",
            replacement_attestation,
        )
        object.__setattr__(
            repository,
            "_authority_binding_seal",
            forged_instance_seal,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="construction seal",
        ):
            repository.validate_authority()
    finally:
        harness.close()


def _fake_model_invocation_claim(label: str) -> dict[str, str]:
    body = {
        "schema": "paper-model-invocation-receipt.v1",
        "provider": "caller-selected-provider",
        "model_id": "caller-selected-model",
        "invocation_id": label,
        "prompt_sha256": content_sha256({"prompt": label}),
        "config_sha256": content_sha256({"temperature": 0}),
        "response_sha256": content_sha256({"response": label}),
    }
    return {
        **body,
        "invocation_receipt_sha256": content_sha256(body),
    }


def _opportunity_fixture(
    source_receipt_id: str,
    provenance: Mapping[str, object] | None = None,
) -> dict[str, object]:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    result = {
        **fixture["opportunity"],
        "evidence_ids": [source_receipt_id],
    }
    if provenance is not None:
        result["generation_provenance"] = dict(provenance)
    return result


def _issue_opportunity_source(
    harness: AuthorityHarness,
    *,
    label: str,
    raw: Mapping[str, object],
) -> None:
    _register_raw_claim(
        harness,
        label=label,
        purpose="opportunity",
        claim={
            "schema": "paper-opportunity-source-observation.v2",
            "assertion_type": "source_observation",
            "source_kind": raw["source_kind"],
            "observation": (
                "The compared papers report verifier-guided and "
                "likelihood-only search configurations."
            ),
        },
        subject_id="paper-focus",
        object_id=str(raw["opportunity_id"]),
        predicate=str(raw["source_kind"]),
    )


def test_round6_caller_hashed_model_claim_is_labeled_and_rejected() -> None:
    source_receipt_id = "receipt-round7-model-claim-source"
    raw = _opportunity_fixture(
        source_receipt_id,
        _fake_model_invocation_claim("round7-fake-model"),
    )
    harness = AuthorityHarness()
    try:
        _issue_opportunity_source(
            harness,
            label="model-claim-source",
            raw=raw,
        )

        result = OpportunityAnalyzer(
            authority=harness.authority,
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=dt.datetime(2026, 7, 27, tzinfo=dt.UTC),
        )

        assert result.status == "rejected"
        assert (
            "generation_provenance_unauthenticated_external_claim"
            in result.blockers
        )
        assert result.authority_receipt_id is None
    finally:
        harness.close()


def test_authenticated_journal_receipt_retains_and_binds_model_response(
    tmp_path: Path,
) -> None:
    source_receipt_id = "receipt-round7-authenticated-model-source"
    as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
    raw_without_provenance = _opportunity_fixture(source_receipt_id)
    preview = OpportunityAnalyzer().normalize_opportunity(
        raw_without_provenance,
        evidence=[],
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=as_of,
    )
    generated_design = opportunity_generated_design(preview)
    generated_design_sha256 = content_sha256(generated_design)
    journal = GovernedInvocationJournal(
        tmp_path / "paper-atlas-invocations.jsonl",
        b"paper-atlas-round7-journal-key!!",
    )
    permit = journal.issue_permit(
        permit_id="paper-atlas-round7-permit",
        stage="paper_atlas_opportunity_generation",
        dossier_id="dossier-paper",
        snapshot_id="paper-atlas-round7-snapshot",
        snapshot_sha256=content_sha256({"snapshot": "round7"}),
        context_id="paper-atlas-round7-context",
        context_receipt_sha256=content_sha256({"context": "round7"}),
        evidence_ids=(source_receipt_id,),
        provider="round7-trusted-provider",
        model="round7-trusted-model",
        capability_contract_sha256=(
            PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
        ),
        config_revision="paper-atlas-round7-config",
        candidate_sha256=generated_design_sha256,
        context_created_at="2026-07-27T12:00:00Z",
        issued_at="2026-07-27T12:01:00Z",
        expires_at="2026-07-27T13:01:00Z",
        gateway_id="paper-atlas-round7-gateway",
    )
    journal.record_gateway_receipt(
        permit,
        receipt_id="paper-atlas-round7-journal-receipt",
        model_call_id="paper-atlas-round7-model-call",
        status="completed",
        fallback_used=False,
        critic_status="not_required",
        candidate_sha256=generated_design_sha256,
        created_at="2026-07-27T12:02:00Z",
    )
    harness = AuthorityHarness(invocation_journal=journal)
    try:
        _issue_opportunity_source(
            harness,
            label="authenticated-model-source",
            raw=raw_without_provenance,
        )
        retained_response = {"generated_design": generated_design}
        provenance = (
            harness.authority.register_model_invocation_receipt(
                journal_receipt_id=(
                    "paper-atlas-round7-journal-receipt"
                ),
                retained_response=retained_response,
                input_receipt_ids=(source_receipt_id,),
            )
        )
        raw = {
            **raw_without_provenance,
            "generation_provenance": provenance,
        }

        result = OpportunityAnalyzer(
            authority=harness.authority,
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )

        assert result.status == "accepted"
        assert result.blockers == ()
        assert provenance["schema"] == (
            "paper-authenticated-model-invocation-receipt.v2"
        )
        assert provenance["response_sha256"] == content_sha256(
            retained_response
        )
        assert provenance["generated_design_sha256"] == (
            generated_design_sha256
        )
        authentication_receipt = harness.authority.get_receipt(
            str(provenance["authentication_receipt_id"])
        )
        assert authentication_receipt is not None
        authentication_claim = dict(
            authentication_receipt.claim_payload
        )
        assert authentication_claim["retained_response"] == (
            retained_response
        )
        assert authentication_claim["response_sha256"] == content_sha256(
            retained_response
        )

        tampered_provenance = {
            **provenance,
            "response_sha256": "0" * 64,
        }
        tampered_body = {
            key: value
            for key, value in tampered_provenance.items()
            if key != "invocation_receipt_sha256"
        }
        tampered_provenance["invocation_receipt_sha256"] = (
            content_sha256(tampered_body)
        )
        tampered = OpportunityAnalyzer(
            authority=harness.authority,
        ).normalize_opportunity(
            {
                **raw_without_provenance,
                "generation_provenance": tampered_provenance,
            },
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )
        assert tampered.status == "rejected"
        assert (
            "generation_provenance_authentication_failed"
            in tampered.blockers
        )
        assert tampered.authority_receipt_id is None
    finally:
        harness.close()


def test_postgres_executor_receipt_verification_rechecks_live_namespace() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_a = f"paper_round7_a_{uuid.uuid4().hex[:10]}"
    schema_b = f"paper_round7_b_{uuid.uuid4().hex[:10]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_a}"')
            cursor.execute(f'CREATE SCHEMA "{schema_b}"')
            cursor.execute(f'SET search_path TO "{schema_a}"')
        connection.commit()
        apply_migrations(connection)
        source_claim = {
            "schema": "paper-relation-pair-assertion.v1",
            "subject_id": "paper-a",
            "object_id": "paper-b",
            "predicate": "replicates",
            "observation": "Paper A explicitly replicates Paper B.",
        }
        (
            source_text,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose="relation",
            claim_payload=source_claim,
        )
        source_hash = content_sha256(source_text)
        now = "2026-07-27T13:00:00Z"
        admission = {
            "source_id": "round7-pg-governed-source",
            "target_status": "canonical_verified",
            "trust_ceiling": "primary",
            "quality": {"authority": 1.0, "originality": 1.0},
            "blockers": [],
            "reasons": [
                "round7 live fixture is an admitted original paper source"
            ],
            "identity": {
                "identity_key": "https://example.test/round7/pg",
                "canonical_url": "https://example.test/round7/pg",
                "verified": True,
                "independent_evidence_count": 1,
                "evidence_ids": ["round7-pg-capture"],
                "conflicts": [],
            },
        }
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO research_dossiers
                  (id, slug, title, thesis, status, maturity, priority,
                   privacy_scope, primary_topic_id, version, created_at,
                   updated_at, raw_json)
                VALUES
                  ('dossier-paper', 'dossier-paper', 'Paper dossier',
                   'Round 7 PostgreSQL authority', 'investigating',
                   'researching', 'p0', 'public', NULL, 1, %s, %s, '{}')
                """,
                (now, now),
            )
            cursor.execute(
                """
                INSERT INTO source_documents
                  (id, source_url, title, source_type, privacy_scope,
                   license_status, extraction_method, raw_json, created_at,
                   updated_at)
                VALUES
                  ('round7-pg-document', 'https://example.test/round7/pg',
                   'Round 7 PostgreSQL source', 'paper', 'public',
                   'private_review_required', 'round7-fixture', '{}', %s, %s)
                """,
                (now, now),
            )
            cursor.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text,
                   char_count, content_hash, raw_json, created_at)
                VALUES
                  ('round7-pg-chunk', 'round7-pg-document', 0, '[]', %s,
                   %s, %s, '{}', %s)
                """,
                (
                    source_text,
                    len(source_text),
                    content_sha256(source_text),
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO dossier_evidence
                  (id, dossier_id, evidence_id, evidence_type, ref_type,
                   ref_id, source_document_id, document_chunk_id,
                   relation_type, claim_type, confidence, privacy_scope,
                   position, added_at, raw_json)
                VALUES
                  ('round7-pg-dossier-evidence', 'dossier-paper',
                   'round7-pg-source', 'document', 'source_document',
                   'round7-pg-document', 'round7-pg-document',
                   'round7-pg-chunk', 'supports', 'fact', 1.0, 'public',
                   0, %s, '{}')
                """,
                (now,),
            )
            cursor.execute(
                """
                INSERT INTO source_universe_sources
                  (id, identity_key, display_name, source_type, canonical_url,
                   lifecycle_status, trust_ceiling, parent_entity_id,
                   privacy_scope, quality_json, admission_json,
                   refresh_policy_json, created_at, updated_at, raw_json)
                VALUES
                  ('round7-pg-governed-source',
                   'https://example.test/round7/pg',
                   'Round 7 PostgreSQL source', 'paper',
                   'https://example.test/round7/pg', 'canonical_verified',
                   'primary', NULL, 'public', %s, %s, '{}', %s, %s, '{}')
                """,
                (
                    canonical_json(admission["quality"]),
                    canonical_json(admission),
                    now,
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_capture_receipts_v2
                  (id, source_id, success, captured_at, method,
                   content_sha256, body_bytes, status_code, error_type,
                   privacy_scope, raw_json)
                VALUES
                  ('round7-pg-capture', 'round7-pg-governed-source', 1, %s,
                   'round7-original-capture', %s, %s, 200, NULL, 'public',
                   '{}')
                """,
                (
                    now,
                    source_hash,
                    len(source_text.encode("utf-8")),
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_document_records_v2
                  (id, canonical_url, source_id, title, author, publisher,
                   privacy_scope, rights_basis, created_at, updated_at,
                   raw_json)
                VALUES
                  ('round7-pg-governed-document',
                   'https://example.test/round7/pg',
                   'round7-pg-governed-source',
                   'Round 7 PostgreSQL source', NULL, 'test publisher',
                   'public', 'private_review_required', %s, %s, '{}')
                """,
                (now, now),
            )
            cursor.execute(
                """
                INSERT INTO source_document_versions_v2
                  (id, document_id, version_number, content_sha256,
                   semantic_sha256, object_path, content_type, byte_count,
                   capture_method, captured_at, privacy_scope, rights_basis,
                   raw_json)
                VALUES
                  ('round7-pg-governed-version',
                   'round7-pg-governed-document', 1, %s, %s,
                   'fixtures/paper_atlas/round7-pg-source.txt',
                   'text/plain', %s, 'round7-original-capture', %s,
                   'public', 'private_review_required', '{}')
                """,
                (
                    source_hash,
                    source_hash,
                    len(source_text.encode("utf-8")),
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_passage_anchors_v2
                  (id, document_id, version_id, representation_id, anchor_key,
                   block_index, block_type, start_offset, end_offset,
                   text_sha256, preview_text, created_at, raw_json)
                VALUES
                  ('round7-pg-anchor', 'round7-pg-governed-document',
                   'round7-pg-governed-version', NULL, 'round7-pg-chunk', 0,
                   'paragraph', 0, %s, %s, %s, %s, '{}')
                """,
                (
                    len(source_text),
                    source_hash,
                    source_text,
                    now,
                ),
            )
        connection.commit()
        authority = RepositoryPaperAuthority(
            connection,
            dialect="postgres",
            issuer_id="paper-atlas-round7-postgres",
            signing_key=b"paper-atlas-round7-postgres-key",
        )
        authority.register_source_extraction(
            extraction_id="round7-pg-extraction",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="relation",
            kind="document_chunk",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            source_evidence_id="round7-pg-source",
            span_start=0,
            span_end=len(source_text),
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        receipt = authority.issue_source_receipt(
            receipt_id="round7-pg-receipt",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="relation",
            kind="document_chunk",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            source_evidence_id="round7-pg-source",
            extraction_id="round7-pg-extraction",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM paper_authority_receipts WHERE id = %s",
                (receipt.id,),
            )
            selected = cursor.fetchone()
            columns = [
                str(getattr(item, "name", item[0]))
                for item in cursor.description or ()
            ]
        assert selected is not None
        stored_row = dict(zip(columns, selected, strict=True))

        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema_b}"')
        connection.commit()
        apply_migrations(connection)
        with connection.cursor() as executor:
            with pytest.raises(
                EvidenceAuthorityIntegrityError,
                match="repository namespace binding",
            ):
                authority.verify_stored_receipt_row(
                    stored_row,
                    executor=executor,
                )
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO public")
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_a}" CASCADE')
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_b}" CASCADE')
        connection.commit()
        connection.close()
