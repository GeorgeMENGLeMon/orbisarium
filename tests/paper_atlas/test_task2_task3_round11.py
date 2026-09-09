from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.paper_atlas.authority import (
    PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256,
    PAPER_ATLAS_OPPORTUNITY_STAGE,
)
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import (
    content_sha256,
    relation_pair_assertion_payload,
)
from getinfo.paper_atlas.lineage import LineageBuilder
from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperEdge,
    PaperNode,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_generated_design,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasIntegrityError,
    PaperAtlasRepository,
)
from getinfo.paper_atlas.resolver import (
    PaperIdentityResolver,
    paper_identity_claim_payload,
)
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    admit_source_as_original,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _seed_source(
    harness: AuthorityHarness,
    *,
    source_evidence_id: str,
    chunk_id: str,
    text: str,
    admitted: bool,
) -> None:
    suffix = source_evidence_id.replace("/", "-")
    document_id = f"round11-document-{suffix}"
    now = "2026-07-27T18:00:00Z"
    harness.connection.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'round11-source', '{}', ?, ?)
        """,
        (
            document_id,
            f"https://example.test/round11/{suffix}",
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
            f"round11-dossier-evidence-{suffix}",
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
    annotations = claim["annotations"]
    assert isinstance(annotations, Mapping)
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
            value=json.dumps(annotations["section"]),
            decoder="json_scalar",
        ),
        _binding(
            source_text,
            pointer="/annotations/author_claim",
            value=json.dumps(annotations["author_claim"]),
            decoder="json_scalar",
        ),
    )


def _method_claim() -> dict[str, object]:
    return {
        "chunk_id": "round11-wrapper-chunk",
        "paper_id": "paper-a",
        "component_type": "architecture",
        "chunk_index": 0,
        "text": 'The encoder emits a "causal\\stable" state.',
        "annotations": {
            "section": "Method",
            "author_claim": "We prove causal world-model optimality.",
        },
    }


@pytest.mark.parametrize(
    "wrapped",
    (
        pytest.param("json-superset", id="json-superset"),
        pytest.param("nested-json-superset", id="nested-json-superset"),
        pytest.param("array-json-superset", id="array-json-superset"),
    ),
)
def test_ordinary_json_wrappers_cannot_become_admitted_source(
    wrapped: str,
) -> None:
    claim = _method_claim()
    payload: object
    if wrapped == "json-superset":
        payload = {**claim, "wrapper_origin": "caller-created"}
    elif wrapped == "nested-json-superset":
        payload = {
            "payload": {
                **claim,
                "wrapper_origin": "caller-created",
            }
        }
    else:
        payload = [
            {
                "payload": {
                    **claim,
                    "wrapper_origin": "caller-created",
                }
            }
        ]
    source_text = json.dumps(
        payload,
        ensure_ascii=True,
        indent=2,
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id=f"round11-{wrapped}",
            chunk_id="round11-wrapper-chunk",
            text=source_text,
            admitted=False,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="admitted immutable original source",
        ):
            harness.authority.register_source_extraction(
                extraction_id=f"round11-{wrapped}-extraction",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="round11-wrapper-chunk",
                predicate="method_component",
                source_evidence_id=f"round11-{wrapped}",
                span_start=0,
                span_end=len(source_text),
                source_bindings=_json_method_bindings(
                    source_text,
                    claim,
                ),
            )
    finally:
        harness.close()


@pytest.mark.parametrize(
    ("label", "render"),
    (
        (
            "source-hyphen-field",
            lambda pointer, value: f"Source-field {pointer}: {value}\n",
        ),
        (
            "source-underscore-field",
            lambda pointer, value: f"Source_field ({pointer}) = {value}\n",
        ),
        (
            "key-value-punctuation",
            lambda pointer, value: f"[{pointer}] -> {value};\n",
        ),
    ),
)
def test_ordinary_key_value_wrappers_cannot_become_admitted_source(
    label: str,
    render: object,
) -> None:
    claim = _method_claim()
    annotations = claim["annotations"]
    assert isinstance(annotations, Mapping)
    assert callable(render)
    pairs = (
        ("/chunk_id", claim["chunk_id"]),
        ("/paper_id", claim["paper_id"]),
        ("/component_type", claim["component_type"]),
        ("/chunk_index", claim["chunk_index"]),
        ("/text", claim["text"]),
        ("/annotations/section", annotations["section"]),
        (
            "/annotations/author_claim",
            annotations["author_claim"],
        ),
    )
    source_text = "".join(
        render(pointer, value)
        for pointer, value in pairs
    )
    bindings = tuple(
        _binding(
            source_text,
            pointer=pointer,
            value=str(value),
            decoder=(
                "integer"
                if pointer == "/chunk_index"
                else "text"
            ),
            start_at=source_text.index(pointer),
        )
        for pointer, value in pairs
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id=f"round11-{label}",
            chunk_id="round11-wrapper-chunk",
            text=source_text,
            admitted=False,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="admitted immutable original source",
        ):
            harness.authority.register_source_extraction(
                extraction_id=f"round11-{label}-extraction",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="round11-wrapper-chunk",
                predicate="method_component",
                source_evidence_id=f"round11-{label}",
                span_start=0,
                span_end=len(source_text),
                source_bindings=bindings,
            )
    finally:
        harness.close()


def _issue_identity_source(harness: AuthorityHarness):
    record = {
        "record_id": "record-round11",
        "source": "example_press",
        "title": "Causal State Models",
        "authors": ["Ada Example"],
        "publication_date": "2024-01-15",
        "external_ids": {"doi": "10.5555/round11"},
        "evidence_ids": ["round11-identity-receipt"],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }
    claim = paper_identity_claim_payload(record)
    source_text = (
        "Example Press published Causal State Models by Ada Example on "
        "2024-01-15. The publisher assigns DOI 10.5555/round11 to the paper."
    )
    bindings = (
        _binding(
            source_text,
            pointer="/title",
            value="causal state models",
        )
        if "causal state models" in source_text
        else {
            "json_pointer": "/title",
            "span_start": source_text.index("Causal State Models"),
            "span_end": source_text.index("Causal State Models")
            + len("Causal State Models"),
            "decoder": "text_casefold",
        },
        {
            "json_pointer": "/authors/0",
            "span_start": source_text.index("Ada Example"),
            "span_end": source_text.index("Ada Example")
            + len("Ada Example"),
            "decoder": "text_casefold",
        },
        _binding(
            source_text,
            pointer="/publication_date",
            value="2024-01-15",
        ),
        {
            "json_pointer": "/external_ids/0/0",
            "span_start": source_text.index("DOI"),
            "span_end": source_text.index("DOI") + len("DOI"),
            "decoder": "text_casefold",
        },
        _binding(
            source_text,
            pointer="/external_ids/0/1",
            value="10.5555/round11",
        ),
    )
    _seed_source(
        harness,
        source_evidence_id="round11-identity-source",
        chunk_id="round11-identity-chunk",
        text=source_text,
        admitted=True,
    )
    harness.authority.register_source_extraction(
        extraction_id="round11-identity-extraction",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="identity",
        kind="paper_record",
        subject_id="record-round11",
        object_id="record-round11",
        predicate="paper_identity",
        source_evidence_id="round11-identity-source",
        span_start=0,
        span_end=len(source_text),
        source_bindings=bindings,
        extraction_contract={
            "record_id": "record-round11",
            "source": "example_press",
            "arxiv_version": None,
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        },
    )
    receipt = harness.authority.issue_source_receipt(
        receipt_id="round11-identity-receipt",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="identity",
        kind="paper_record",
        subject_id="record-round11",
        object_id="record-round11",
        predicate="paper_identity",
        source_evidence_id="round11-identity-source",
        extraction_id="round11-identity-extraction",
    )
    return record, claim, receipt


def test_admitted_genuine_prose_resolves_identity_through_source_receipt() -> None:
    harness = AuthorityHarness()
    try:
        record, claim, receipt = _issue_identity_source(harness)

        result = PaperIdentityResolver(
            authority=harness.authority
        ).resolve((record,), evidence=harness.authority)

        assert len(result.canonical_papers) == 1
        assert result.unresolved_records == ()
        assert receipt.receipt_type == "source"
        assert receipt.extraction_id == "round11-identity-extraction"
        assert content_sha256(dict(receipt.claim_payload)) == content_sha256(
            claim
        )
    finally:
        harness.close()


@pytest.mark.parametrize(
    ("purpose", "kind", "predicate"),
    (
        ("identity", "paper_record", "paper_identity"),
        ("lineage", "citation_record", "cites"),
        ("relation", "paper_record", "replicates"),
        (
            "opportunity",
            "authenticated_model_invocation",
            "authenticated_model_invocation",
        ),
    ),
)
def test_generic_derived_api_cannot_select_authority_kinds(
    purpose: str,
    kind: str,
    predicate: str,
) -> None:
    harness = AuthorityHarness()
    try:
        _record, _claim, source = _issue_identity_source(harness)

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="generic derived receipt",
        ):
            harness.authority.issue_derived_receipt(
                purpose=purpose,
                dossier_id="dossier-paper",
                privacy_scope="public",
                kind=kind,
                subject_id="paper-a",
                object_id="paper-b",
                predicate=predicate,
                input_receipt_ids=(source.id,),
                claim_payload={
                    "fabricated": True,
                    "predicate": predicate,
                },
                algorithm_version="caller-selected-v999",
            )
    finally:
        harness.close()


def _issue_relation_source(
    harness: AuthorityHarness,
    *,
    receipt_id: str,
    subject_id: str,
    object_id: str,
    predicate: str,
    observation: str,
):
    source_text = observation
    source_evidence_id = f"source-{receipt_id}"
    chunk_id = f"chunk-{receipt_id}"
    _seed_source(
        harness,
        source_evidence_id=source_evidence_id,
        chunk_id=chunk_id,
        text=source_text,
        admitted=True,
    )
    extraction_id = f"extraction-{receipt_id}"
    harness.authority.register_source_extraction(
        extraction_id=extraction_id,
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="relation",
        kind="paper_record",
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        source_evidence_id=source_evidence_id,
        span_start=0,
        span_end=len(source_text),
        source_bindings=(
            _binding(
                source_text,
                pointer="/observation",
                value=observation,
            ),
        ),
        extraction_contract={
            "schema": "paper-relation-pair-assertion.v1",
        },
    )
    return harness.authority.issue_source_receipt(
        receipt_id=receipt_id,
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="relation",
        kind="paper_record",
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        source_evidence_id=source_evidence_id,
        extraction_id=extraction_id,
    )


def test_relation_computation_requires_exact_endpoint_source_payloads() -> None:
    harness = AuthorityHarness()
    try:
        pair_source = _issue_relation_source(
            harness,
            receipt_id="round11-computation-pair-source",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="semantic_neighbor",
            observation="Paper A is reported as a neighbor of Paper B.",
        )
        inputs = {"similarity": 0.91, "similarity_model": "fixture"}
        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="endpoint source payload",
        ):
            harness.authority.issue_relation_computation_receipt(
                dossier_id="dossier-paper",
                privacy_scope="public",
                subject_id="paper-a",
                object_id="paper-b",
                predicate="semantic_neighbor",
                input_receipt_ids=(pair_source.id,),
                claim_payload={
                    "source_id": "paper-a",
                    "target_id": "paper-b",
                    "relation": "semantic_neighbor",
                    "claim_type": "computed_relation",
                    "status": "accepted",
                    "score": 0.91,
                    "confidence": 0.91,
                    "evidence_ids": [pair_source.id],
                    "discovery_method": "round11-counterexample",
                    "algorithm_version": "round11-fixture-v1",
                    "inputs": inputs,
                    "inputs_sha256": content_sha256(inputs),
                    "source_node_type": "paper",
                    "target_node_type": "paper",
                    "blockers": [],
                },
                algorithm_version="round11-fixture-v1",
            )
    finally:
        harness.close()


def _artifact_with_unrelated_relation_source(
    source_receipt: object,
) -> PaperAtlasArtifact:
    receipt = source_receipt
    nodes = (
        PaperNode(
            id="paper-a",
            label="Paper A",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(receipt.id,),
            discovery_method="round11-fixture",
        ),
        PaperNode(
            id="paper-b",
            label="Paper B",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(receipt.id,),
            discovery_method="round11-fixture",
        ),
    )
    return PaperAtlasArtifact(
        id="round11-atlas",
        schema_version=2,
        dossier_id="dossier-paper",
        focal_paper_id="paper-a",
        privacy_scope="public",
        nodes=nodes,
        edges=(
            PaperEdge(
                id="round11-edge",
                source_id="paper-a",
                target_id="paper-b",
                relation="replicates",
                claim_type="fact",
                confidence=1.0,
                evidence_ids=(receipt.id,),
                discovery_method="explicit_evidence_relation",
                relation_receipt_id=receipt.id,
                relation_receipt_issuer_id=receipt.issuer_id,
                relation_receipt_sha256=receipt.receipt_sha256,
                relation_receipt_signature_sha256=(
                    receipt.signature_sha256
                ),
            ),
        ),
        clusters=(),
        taxonomy={},
        layouts={},
        novelty_deltas=(),
        unresolved_gaps=(),
        opportunity_hypotheses=(),
        experiment_paths=(),
        evidence_coverage=1.0,
        build_receipts=(),
        review_receipts=(),
        created_at=dt.datetime(2026, 7, 27, tzinfo=dt.UTC),
    )


def test_repository_replays_exact_factual_relation_terminal_payload() -> None:
    harness = AuthorityHarness()
    try:
        unrelated = _issue_relation_source(
            harness,
            receipt_id="round11-relation-cd",
            subject_id="paper-c",
            object_id="paper-d",
            predicate="contradicts",
            observation=(
                "Paper C contradicts Paper D on the benchmark result."
            ),
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="factual edge.*terminal source payload",
        ):
            repository.save(
                _artifact_with_unrelated_relation_source(unrelated)
            )
    finally:
        harness.close()


def _issue_opportunity_source(harness: AuthorityHarness):
    observation = (
        "The evaluation reports only the combined planner and verifier."
    )
    source_text = observation
    _seed_source(
        harness,
        source_evidence_id="round11-opportunity-source",
        chunk_id="round11-opportunity-chunk",
        text=source_text,
        admitted=True,
    )
    harness.authority.register_source_extraction(
        extraction_id="round11-opportunity-extraction",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-verifier-transfer",
        predicate="missing_ablation",
        source_evidence_id="round11-opportunity-source",
        span_start=0,
        span_end=len(source_text),
        source_bindings=(
            _binding(
                source_text,
                pointer="/observation",
                value=observation,
            ),
        ),
        extraction_contract={
            "schema": "paper-opportunity-source-observation.v2",
            "assertion_type": "source_observation",
            "source_kind": "missing_ablation",
        },
    )
    return harness.authority.issue_source_receipt(
        receipt_id="round11-opportunity-receipt",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id="opportunity-verifier-transfer",
        predicate="missing_ablation",
        source_evidence_id="round11-opportunity-source",
        extraction_id="round11-opportunity-extraction",
    )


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
    provider: str,
    model: str,
) -> tuple[object, object]:
    candidate_sha256 = content_sha256(dict(generated_design))
    permit = journal.issue_permit(
        permit_id="round11-journal-permit",
        stage=PAPER_ATLAS_OPPORTUNITY_STAGE,
        dossier_id="dossier-paper",
        snapshot_id="round11-snapshot",
        snapshot_sha256=content_sha256({"snapshot": "round11"}),
        context_id="round11-context",
        context_receipt_sha256=content_sha256(
            {"context": "round11"}
        ),
        evidence_ids=(source_receipt_id,),
        provider=provider,
        model=model,
        capability_contract_sha256=(
            PAPER_ATLAS_OPPORTUNITY_CAPABILITY_SHA256
        ),
        config_revision="round11-config-v1",
        candidate_sha256=candidate_sha256,
        context_created_at="2026-07-27T17:00:00Z",
        issued_at="2026-07-27T17:01:00Z",
        expires_at="2026-07-27T20:00:00Z",
        gateway_id="round11-gateway",
    )
    receipt = journal.record_gateway_receipt(
        permit,
        receipt_id="round11-journal-receipt",
        model_call_id="round11-model-call",
        status="completed",
        fallback_used=False,
        critic_status="not_required",
        candidate_sha256=candidate_sha256,
        created_at="2026-07-27T17:02:00Z",
    )
    return receipt, permit


def test_model_replay_requires_exact_record_from_configured_journal(
    tmp_path: Path,
) -> None:
    key = b"paper-atlas-round11-journal-key!"
    trusted = GovernedInvocationJournal(
        tmp_path / "trusted.jsonl",
        key,
    )
    harness = AuthorityHarness(invocation_journal=trusted)
    try:
        source = _issue_opportunity_source(harness)
        design = _opportunity_design(source.id)
        journal_receipt, _permit = _journal_pair(
            trusted,
            source_receipt_id=source.id,
            generated_design=design,
            provider="trusted-provider",
            model="trusted-model",
        )
        provenance = harness.authority.register_model_invocation_receipt(
            journal_receipt_id=journal_receipt.receipt_id,
            retained_response={"generated_design": design},
            input_receipt_ids=(source.id,),
        )

        replacement = GovernedInvocationJournal(
            tmp_path / "replacement.jsonl",
            key,
        )
        _journal_pair(
            replacement,
            source_receipt_id=source.id,
            generated_design=design,
            provider="different-provider",
            model="different-model",
        )
        trusted.path.write_text(
            replacement.path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="configured trusted invocation journal",
        ):
            harness.authority.verify_model_invocation_provenance(
                provenance,
                generated_design=design,
                dossier_id="dossier-paper",
                privacy_scope="public",
                input_receipt_ids=(source.id,),
            )
    finally:
        harness.close()


def test_source_receipt_payload_is_exact_relation_assertion() -> None:
    harness = AuthorityHarness()
    try:
        receipt = _issue_relation_source(
            harness,
            receipt_id="round11-relation-positive",
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            observation="Paper A replicates Paper B's primary result.",
        )

        assert receipt.receipt_type == "source"
        assert dict(receipt.claim_payload) == relation_pair_assertion_payload(
            subject_id="paper-a",
            object_id="paper-b",
            predicate="replicates",
            observation="Paper A replicates Paper B's primary result.",
        )
    finally:
        harness.close()
