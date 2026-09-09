from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import canonical_json, content_sha256
from getinfo.paper_atlas.lineage import LineageBuilder
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_generated_design,
)
from getinfo.paper_atlas.relations import RelationMiner
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    admit_source_as_original,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"
PAPER_ATLAS_OPPORTUNITY_STAGE = "paper_atlas_opportunity_generation"
PAPER_ATLAS_OPPORTUNITY_CAPABILITY = {
    "schema": "paper-atlas-opportunity-generation-capability.v1",
    "stage": PAPER_ATLAS_OPPORTUNITY_STAGE,
    "purpose": "generate_falsifiable_research_opportunity",
}
PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256 = content_sha256(
    PAPER_ATLAS_OPPORTUNITY_CAPABILITY
)


def _seed_source(
    harness: AuthorityHarness,
    *,
    source_evidence_id: str,
    chunk_id: str,
    text: str,
    admitted: bool = True,
) -> None:
    suffix = source_evidence_id.replace("/", "-")
    document_id = f"round9-document-{suffix}"
    now = "2026-07-27T15:00:00Z"
    harness.connection.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'round9-retained-source', '{}', ?, ?)
        """,
        (
            document_id,
            f"https://example.test/round9/{suffix}",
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
            f"round9-dossier-evidence-{suffix}",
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


def _binding(
    source_text: str,
    *,
    pointer: str,
    value: str,
    decoder: str = "text",
    start_at: int = 0,
) -> dict[str, object]:
    start = source_text.index(value, start_at)
    return {
        "json_pointer": pointer,
        "span_start": start,
        "span_end": start + len(value),
        "decoder": decoder,
    }


def _json_method_bindings(
    source_text: str,
    claim: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    chunk_index_marker = '"chunk_index": 0'
    chunk_index_start = source_text.index(chunk_index_marker)
    chunk_index_start += len(chunk_index_marker) - 1
    return (
        _binding(
            source_text,
            pointer="/chunk_id",
            value=json.dumps(claim["chunk_id"]),
            decoder="json_scalar",
        ),
        _binding(
            source_text,
            pointer="/paper_id",
            value=json.dumps(claim["paper_id"]),
            decoder="json_scalar",
        ),
        _binding(
            source_text,
            pointer="/component_type",
            value=json.dumps(claim["component_type"]),
            decoder="json_scalar",
        ),
        {
            "json_pointer": "/chunk_index",
            "span_start": chunk_index_start,
            "span_end": chunk_index_start + 1,
            "decoder": "json_scalar",
        },
        _binding(
            source_text,
            pointer="/text",
            value=json.dumps(claim["text"]),
            decoder="json_scalar",
        ),
        _binding(
            source_text,
            pointer="/annotations/section",
            value=json.dumps(claim["annotations"]["section"]),  # type: ignore[index]
            decoder="json_scalar",
        ),
        _binding(
            source_text,
            pointer="/annotations/author_claim",
            value=json.dumps(
                claim["annotations"]["author_claim"]  # type: ignore[index]
            ),
            decoder="json_scalar",
        ),
    )


@pytest.mark.parametrize(
    "source_text",
    (
        pytest.param(
            json.dumps(
                {
                    "chunk_id": "round9-json-chunk",
                    "paper_id": "paper-a",
                    "component_type": "architecture",
                    "chunk_index": 0,
                    "text": "The model uses a two-layer transformer encoder.",
                    "annotations": {
                        "section": "Method",
                        "author_claim": (
                            "We prove causal world-model optimality."
                        ),
                    },
                },
                indent=2,
            ),
            id="pretty-json",
        ),
        pytest.param(
            "\n\t"
            + json.dumps(
                {
                    "chunk_id": "round9-json-chunk",
                    "paper_id": "paper-a",
                    "component_type": "architecture",
                    "chunk_index": 0,
                    "text": "The model uses a two-layer transformer encoder.",
                    "annotations": {
                        "section": "Method",
                        "author_claim": (
                            "We prove causal world-model optimality."
                        ),
                    },
                },
                separators=(", ", ": "),
            )
            + "\n  ",
            id="json-with-whitespace",
        ),
        pytest.param(
            "Untrusted extraction follows.\n"
            + json.dumps(
                {
                    "chunk_id": "round9-json-chunk",
                    "paper_id": "paper-a",
                    "component_type": "architecture",
                    "chunk_index": 0,
                    "text": "The model uses a two-layer transformer encoder.",
                    "annotations": {
                        "section": "Method",
                        "author_claim": (
                            "We prove causal world-model optimality."
                        ),
                    },
                },
                indent=2,
            )
            + "\nEnd untrusted extraction.",
            id="json-with-prefix-and-suffix",
        ),
    ),
)
def test_claim_envelope_json_variants_are_not_authoritative_source(
    source_text: str,
) -> None:
    claim = {
        "chunk_id": "round9-json-chunk",
        "paper_id": "paper-a",
        "component_type": "architecture",
        "chunk_index": 0,
        "text": "The model uses a two-layer transformer encoder.",
        "annotations": {
            "section": "Method",
            "author_claim": "We prove causal world-model optimality.",
        },
    }
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="round9-json-wrapper",
            chunk_id="round9-json-chunk",
            text=source_text,
            admitted=False,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="admitted immutable original source",
        ):
            harness.authority.register_source_extraction(
                extraction_id="round9-json-wrapper-extraction",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="round9-json-chunk",
                predicate="method_component",
                source_evidence_id="round9-json-wrapper",
                span_start=0,
                span_end=len(source_text),
                source_bindings=_json_method_bindings(source_text, claim),
            )
    finally:
        harness.close()


def test_textual_source_field_pointer_envelope_is_not_authoritative_source() -> None:
    source_text = (
        "Source field /chunk_id: round9-text-wrapper-chunk\n"
        "Source field /paper_id: paper-a\n"
        "Source field /component_type: architecture\n"
        "Source field /chunk_index: 0\n"
        "Source field /text: The model uses a two-layer transformer encoder.\n"
        "Source field /annotations/section: Method\n"
        "Source field /annotations/author_claim: "
        "We prove causal world-model optimality.\n"
    )
    bindings = (
        _binding(
            source_text,
            pointer="/chunk_id",
            value="round9-text-wrapper-chunk",
        ),
        _binding(source_text, pointer="/paper_id", value="paper-a"),
        _binding(
            source_text,
            pointer="/component_type",
            value="architecture",
        ),
        _binding(
            source_text,
            pointer="/chunk_index",
            value="0",
            decoder="integer",
            start_at=source_text.index("Source field /chunk_index:"),
        ),
        _binding(
            source_text,
            pointer="/text",
            value="The model uses a two-layer transformer encoder.",
        ),
        _binding(
            source_text,
            pointer="/annotations/section",
            value="Method",
        ),
        _binding(
            source_text,
            pointer="/annotations/author_claim",
            value="We prove causal world-model optimality.",
        ),
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="round9-text-wrapper",
            chunk_id="round9-text-wrapper-chunk",
            text=source_text,
            admitted=False,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="admitted immutable original source",
        ):
            harness.authority.register_source_extraction(
                extraction_id="round9-text-wrapper-extraction",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="round9-text-wrapper-chunk",
                predicate="method_component",
                source_evidence_id="round9-text-wrapper",
                span_start=0,
                span_end=len(source_text),
                source_bindings=bindings,
            )
    finally:
        harness.close()


def test_raw_lineage_extraction_receipt_builds_factual_edge_end_to_end() -> None:
    observation = "Paper A cites Paper B in its related-work section."
    source_text = (
        "The retained related-work passage says: "
        f"{observation} "
        "The source record identifies paper-a as the citing work and paper-b "
        "as the cited work. Its predicate is cites, its direction rule is "
        "citation_direction, and its extraction contract is "
        "paper-lineage-source-assertion.v1."
    )
    bindings = (
        _binding(
            source_text,
            pointer="/schema",
            value="paper-lineage-source-assertion.v1",
        ),
        _binding(source_text, pointer="/subject_id", value="paper-a"),
        _binding(source_text, pointer="/object_id", value="paper-b"),
        _binding(source_text, pointer="/predicate", value="cites"),
        _binding(
            source_text,
            pointer="/direction_policy",
            value="citation_direction",
        ),
        _binding(
            source_text,
            pointer="/observation",
            value=observation,
        ),
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="round9-lineage-source",
            chunk_id="round9-lineage-chunk",
            text=source_text,
        )
        harness.authority.register_source_extraction(
            extraction_id="round9-lineage-extraction",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="lineage",
            kind="citation_record",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="cites",
            source_evidence_id="round9-lineage-source",
            span_start=0,
            span_end=len(source_text),
            source_bindings=bindings,
        )
        receipt = harness.authority.issue_source_receipt(
            receipt_id="round9-lineage-receipt",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="lineage",
            kind="citation_record",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="cites",
            source_evidence_id="round9-lineage-source",
            extraction_id="round9-lineage-extraction",
        )

        result = LineageBuilder().build(
            "paper-a",
            (
                {
                    "paper_id": "paper-a",
                    "publication_date": "2024-01-01",
                },
                {
                    "paper_id": "paper-b",
                    "publication_date": "2023-01-01",
                },
            ),
            (
                {
                    "relation_id": "round9-lineage-edge",
                    "source_id": "paper-a",
                    "target_id": "paper-b",
                    "relation": "cites",
                    "evidence_ids": [receipt.id],
                },
            ),
            harness.authority,
            dossier_id="dossier-paper",
            privacy_scope="public",
        )

        assert tuple(
            edge.relation_id for edge in result.factual_edges
        ) == ("round9-lineage-edge",)
        assert result.candidate_edges == ()
        assert dict(receipt.claim_payload) == {
            "schema": "paper-lineage-source-assertion.v1",
            "subject_id": "paper-a",
            "object_id": "paper-b",
            "predicate": "cites",
            "direction_policy": "citation_direction",
            "observation": observation,
        }
        assert receipt.claim_payload_sha256 == content_sha256(
            dict(receipt.claim_payload)
        )
    finally:
        harness.close()


def test_relation_source_registration_rejects_unrelated_pair_claim() -> None:
    source_text = (
        "The retained survey states that paper-c and paper-d are discussed "
        "together. Its relation is discusses, supported by the observation "
        "that the survey compares unrelated systems."
    )
    claim = {
        "paper_ids": ["paper-c", "paper-d"],
        "feature": "discusses",
        "values": ["the survey compares unrelated systems"],
    }
    bindings = (
        _binding(source_text, pointer="/paper_ids/0", value="paper-c"),
        _binding(source_text, pointer="/paper_ids/1", value="paper-d"),
        _binding(source_text, pointer="/feature", value="discusses"),
        _binding(
            source_text,
            pointer="/values/0",
            value="the survey compares unrelated systems",
        ),
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="round9-unrelated-relation-source",
            chunk_id="round9-unrelated-relation-chunk",
            text=source_text,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="relation source extraction schema or binding mismatch",
        ):
            harness.authority.register_source_extraction(
                extraction_id="round9-unrelated-relation-extraction",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="relation",
                kind="paper_record",
                subject_id="paper-a",
                object_id="paper-b",
                predicate="replicates",
                source_evidence_id="round9-unrelated-relation-source",
                span_start=0,
                span_end=len(source_text),
                source_bindings=bindings,
            )
        assert claim["feature"] == "discusses"
    finally:
        harness.close()


def test_relation_miner_rejects_corpus_content_substituted_for_signed_payload() -> None:
    signed_payload = {
        "schema": "paper-relation-pair-assertion.v1",
        "subject_id": "paper-a",
        "object_id": "paper-b",
        "predicate": "replicates",
        "observation": "Paper A reproduces Paper B's reported result.",
    }
    substituted_content = {
        "schema": "paper-relation-pair-assertion.v1",
        "subject_id": "paper-c",
        "object_id": "paper-d",
        "predicate": "discusses",
        "observation": "An unrelated survey discusses papers C and D.",
    }
    harness = AuthorityHarness()
    try:
        source_text = signed_payload["observation"]
        _seed_source(
            harness,
            source_evidence_id="round9-signed-relation-original",
            chunk_id="round9-signed-relation-chunk",
            text=source_text,
        )
        harness.authority.register_source_extraction(
            extraction_id="round9-signed-relation-extraction",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="relation",
            kind="paper_record",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            source_evidence_id="round9-signed-relation-original",
            span_start=0,
            span_end=len(source_text),
            source_bindings=(
                _binding(
                    source_text,
                    pointer="/observation",
                    value=source_text,
                ),
            ),
            extraction_contract={
                "schema": "paper-relation-pair-assertion.v1",
            },
        )
        harness.authority.issue_source_receipt(
            receipt_id="round9-signed-relation-source",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="relation",
            kind="paper_record",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            source_evidence_id="round9-signed-relation-original",
            extraction_id="round9-signed-relation-extraction",
        )
        corpus = {
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "paper_ids": ["paper-a", "paper-b", "paper-c", "paper-d"],
            "evidence": [
                {
                    "id": "round9-signed-relation-source",
                    "dossier_id": "dossier-paper",
                    "privacy_scope": "public",
                    "kind": "paper_record",
                    "authorized": True,
                    "paper_ids": ["paper-a", "paper-b"],
                    "predicate": "replicates",
                    "content": substituted_content,
                    "content_sha256": content_sha256(
                        substituted_content
                    ),
                }
            ],
            "explicit_relations": [
                {
                    "source_id": "paper-a",
                    "target_id": "paper-b",
                    "relation": "replicates",
                    "evidence_ids": ["round9-signed-relation-source"],
                }
            ],
        }

        result = RelationMiner(authority=harness.authority).mine(
            corpus,
            "paper-a",
        )

        assert result.relations == ()
        assert (
            "authority_evidence_content_mismatch:"
            "round9-signed-relation-source"
            in result.candidates[0].blockers
        )
    finally:
        harness.close()


def _opportunity_source_receipt(harness: AuthorityHarness) -> str:
    observation = (
        "The evaluation reports only the combined planner and verifier."
    )
    source_text = (
        f"The retained evaluation section states: {observation} "
        "This is a source_observation classified as missing_ablation under "
        "the paper-opportunity-source-observation.v2 extraction contract."
    )
    bindings = (
        _binding(
            source_text,
            pointer="/schema",
            value="paper-opportunity-source-observation.v2",
        ),
        _binding(
            source_text,
            pointer="/assertion_type",
            value="source_observation",
        ),
        _binding(
            source_text,
            pointer="/source_kind",
            value="missing_ablation",
        ),
        _binding(
            source_text,
            pointer="/observation",
            value=observation,
        ),
    )
    _seed_source(
        harness,
        source_evidence_id="round9-opportunity-source",
        chunk_id="round9-opportunity-chunk",
        text=source_text,
    )
    harness.authority.register_source_extraction(
        extraction_id="round9-opportunity-extraction",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-verifier-transfer",
        predicate="missing_ablation",
        source_evidence_id="round9-opportunity-source",
        span_start=0,
        span_end=len(source_text),
        source_bindings=bindings,
    )
    receipt = harness.authority.issue_source_receipt(
        receipt_id="round9-opportunity-receipt",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-verifier-transfer",
        predicate="missing_ablation",
        source_evidence_id="round9-opportunity-source",
        extraction_id="round9-opportunity-extraction",
    )
    return receipt.id


def _opportunity_design(source_receipt_id: str) -> dict[str, object]:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    raw = {
        **fixture["opportunity"],
        "evidence_ids": [source_receipt_id],
    }
    preview = OpportunityAnalyzer().normalize_opportunity(
        raw,
        evidence=[],
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=dt.datetime(2026, 7, 27, tzinfo=dt.UTC),
    )
    return opportunity_generated_design(preview)


def _journal_pair(
    journal: GovernedInvocationJournal,
    *,
    source_receipt_id: str,
    generated_design: Mapping[str, object],
    stage: str,
    capability_contract_sha256: str,
    label: str,
) -> tuple[object, object]:
    candidate_sha256 = content_sha256(dict(generated_design))
    permit = journal.issue_permit(
        permit_id=f"round9-{label}-permit",
        stage=stage,
        dossier_id="dossier-paper",
        snapshot_id=f"round9-{label}-snapshot",
        snapshot_sha256=content_sha256({"snapshot": label}),
        context_id=f"round9-{label}-context",
        context_receipt_sha256=content_sha256({"context": label}),
        evidence_ids=(source_receipt_id,),
        provider="round9-provider",
        model="round9-model",
        capability_contract_sha256=capability_contract_sha256,
        config_revision="round9-config-v1",
        candidate_sha256=candidate_sha256,
        context_created_at="2026-07-27T14:00:00Z",
        issued_at="2026-07-27T14:01:00Z",
        expires_at="2026-07-27T16:00:00Z",
        gateway_id="round9-gateway",
    )
    receipt = journal.record_gateway_receipt(
        permit,
        receipt_id=f"round9-{label}-journal-receipt",
        model_call_id=f"round9-{label}-model-call",
        status="completed",
        fallback_used=False,
        critic_status="not_required",
        candidate_sha256=candidate_sha256,
        created_at="2026-07-27T14:02:00Z",
    )
    return receipt, permit


@pytest.mark.parametrize(
    ("stage", "capability_contract_sha256", "label"),
    (
        (
            "unrelated_email_drafting",
            PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256,
            "wrong-stage",
        ),
        (
            PAPER_ATLAS_OPPORTUNITY_STAGE,
            content_sha256(
                {
                    "schema": "email-drafting-capability.v1",
                    "purpose": "draft_email",
                }
            ),
            "wrong-capability",
        ),
    ),
)
def test_model_journal_registration_rejects_wrong_purpose_pair(
    tmp_path: Path,
    stage: str,
    capability_contract_sha256: str,
    label: str,
) -> None:
    journal = GovernedInvocationJournal(
        tmp_path / f"{label}.jsonl",
        b"paper-atlas-round9-journal-key!!",
    )
    harness = AuthorityHarness(invocation_journal=journal)
    try:
        source_receipt_id = _opportunity_source_receipt(harness)
        generated_design = _opportunity_design(source_receipt_id)
        journal_receipt, _permit = _journal_pair(
            journal,
            source_receipt_id=source_receipt_id,
            generated_design=generated_design,
            stage=stage,
            capability_contract_sha256=capability_contract_sha256,
            label=label,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="Paper Atlas opportunity journal purpose mismatch",
        ):
            harness.authority.register_model_invocation_receipt(
                journal_receipt_id=journal_receipt.receipt_id,
                retained_response={
                    "generated_design": generated_design,
                },
                input_receipt_ids=(source_receipt_id,),
            )
    finally:
        harness.close()


def test_model_journal_replay_rejects_authentic_wrong_stage_pair(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(
        tmp_path / "wrong-stage-replay.jsonl",
        b"paper-atlas-round9-journal-key!!",
    )
    harness = AuthorityHarness(invocation_journal=journal)
    try:
        source_receipt_id = _opportunity_source_receipt(harness)
        generated_design = _opportunity_design(source_receipt_id)
        journal_receipt, journal_permit = _journal_pair(
            journal,
            source_receipt_id=source_receipt_id,
            generated_design=generated_design,
            stage="unrelated_email_drafting",
            capability_contract_sha256=(
                PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
            ),
            label="wrong-stage-replay",
        )
        retained_response = {"generated_design": generated_design}
        receipt_payload = journal_receipt.to_dict()
        permit_payload = journal_permit.to_dict()
        authentication_claim = {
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
            "input_receipt_ids": [source_receipt_id],
            "journal_receipt": receipt_payload,
            "journal_permit": permit_payload,
            "retained_response": retained_response,
            "response_sha256": content_sha256(retained_response),
            "generated_design_sha256": content_sha256(generated_design),
        }
        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="generic derived receipt",
        ):
            harness.authority.issue_derived_receipt(
                purpose="opportunity",
                dossier_id="dossier-paper",
                privacy_scope="public",
                kind="authenticated_model_invocation",
                subject_id=journal_receipt.receipt_id,
                object_id=journal_receipt.receipt_id,
                predicate="authenticated_model_invocation",
                input_receipt_ids=(source_receipt_id,),
                claim_payload=authentication_claim,
                algorithm_version=(
                    "paper-model-invocation-authenticator.v1"
                ),
            )
    finally:
        harness.close()
