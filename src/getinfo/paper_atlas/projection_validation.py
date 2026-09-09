from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from getinfo.experiments.serialization import blueprint_from_dict
from getinfo.paper_atlas.analysis_provenance import (
    Task23ProducerExecutionRecord,
    Task23ProducerReceipt,
)
from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.dependencies import (
    PaperAtlasAnalysisOutputKind,
    authoritative_object_refs,
    parse_analysis_output,
)
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PaperAtlasArtifact,
)
from getinfo.paper_atlas.integrity import content_sha256, hmac_sha256
from getinfo.paper_atlas.projection_records import (
    PortableExperimentProjection,
    Task4GapRecord,
    accepted_authoritative_refs,
    parse_task4_projection_records,
)


def _one(
    repository: object,
    executor: Any,
    statement: str,
    params: tuple[object, ...],
) -> dict[str, Any] | None:
    return repository._execute_one(executor, statement, params)


def _fail(message: str, error: Exception | None = None) -> None:
    from getinfo.paper_atlas.repository import PaperAtlasIntegrityError

    if error is None:
        raise PaperAtlasIntegrityError(message)
    raise PaperAtlasIntegrityError(message) from error


def _validate_gates_and_attempts(records: object) -> None:
    critic = next(
        item
        for item in records.research.accepted_operations
        if item.operation_name == "skeptical_critique"
    )
    synthesis = next(
        item
        for item in records.research.accepted_operations
        if item.operation_name == "synthesis"
    )
    if (
        critic.parsed_output.payload.gate_decision != "accept"
        or synthesis.parsed_output.payload.completion_recommendation
        != "complete"
    ):
        _fail("Task 4 critic and synthesis gates are not satisfied")
    accepted_attempts = {
        item.attempt_record_sha256
        for item in records.research.accepted_operations
    }
    if not accepted_attempts.issubset(
        set(records.execution.attempt_record_sha256s)
    ):
        _fail("Task 4 execution manifest omits accepted attempts")


def _load_seed(
    repository: object,
    executor: Any,
    artifact: PaperAtlasArtifact,
    records: object,
) -> PaperAtlasArtifact:
    row = _one(
        repository,
        executor,
        """
        SELECT atlas_id, version, schema_version, payload_json, payload_sha256
        FROM paper_atlas_versions
        WHERE id = ?
        """,
        (records.dependency.seed_version_id,),
    )
    if (
        row is None
        or str(row["atlas_id"]) != artifact.id
        or int(row["version"]) != records.dependency.seed_version
        or int(row["schema_version"]) != PAPER_ATLAS_CURRENT_SCHEMA_VERSION
        or str(row["payload_sha256"])
        != records.dependency.seed_content_sha256
    ):
        _fail("Task 4 seed dependency no longer matches repository state")
    try:
        return PaperAtlasArtifact.model_validate_json(str(row["payload_json"]))
    except (ValidationError, ValueError, TypeError) as exc:
        _fail("Task 4 seed dependency is not a valid current artifact", exc)
    raise AssertionError("unreachable")


def _load_analysis_objects(
    repository: object,
    executor: Any,
    artifact: PaperAtlasArtifact,
    records: object,
) -> dict[tuple[str, str], str]:
    known: dict[tuple[str, str], str] = {}
    attestations: set[str] = set()
    for expected in records.dependency.outputs:
        row = _one(
            repository,
            executor,
            """
            SELECT atlas_id, source_atlas_version_id, dossier_id,
                   focal_paper_id, privacy_scope,
                   output_kind, payload_json, payload_sha256,
                   authority_issuer_id, authority_attestation_sha256,
                   identity_authority_receipt_sha256, producer_receipt_id
            FROM paper_atlas_analysis_outputs
            WHERE source_atlas_version_id = ? AND id = ?
            """,
            (expected.source_atlas_version_id, expected.output_id),
        )
        if (
            row is None
            or str(row["atlas_id"]) != artifact.id
            or str(row["source_atlas_version_id"])
            != expected.source_atlas_version_id
            or expected.source_atlas_version_id
            != records.dependency.seed_version_id
            or str(row["dossier_id"]) != artifact.dossier_id
            or str(row["focal_paper_id"]) != artifact.focal_paper_id
            or str(row["privacy_scope"]) != artifact.privacy_scope
            or str(row["output_kind"]) != expected.kind
            or str(row["payload_sha256"]) != expected.payload_sha256
            or row["identity_authority_receipt_sha256"] is None
            or str(row["identity_authority_receipt_sha256"])
            != records.dependency.identity_receipt_sha256
            or row["producer_receipt_id"] is None
            or str(row["producer_receipt_id"])
            != expected.producer_receipt_id
        ):
            _fail(
                f"Task 4 analysis dependency mismatch: {expected.output_id}"
            )
        try:
            output = parse_analysis_output(
                PaperAtlasAnalysisOutputKind(expected.kind),
                json.loads(str(row["payload_json"])),
            )
            resolved_refs = authoritative_object_refs(output)
        except (ValidationError, ValueError, TypeError) as exc:
            _fail(
                f"Task 4 analysis dependency is malformed: "
                f"{expected.output_id}",
                exc,
            )
        receipt_row = _one(
            repository,
            executor,
            """
            SELECT * FROM paper_atlas_task23_producer_receipts
            WHERE source_atlas_version_id=? AND id=?
            """,
            (
                expected.source_atlas_version_id,
                expected.producer_receipt_id,
            ),
        )
        if receipt_row is None:
            _fail(
                f"Task 4 producer receipt is missing: {expected.output_id}"
            )
        try:
            producer_receipt = Task23ProducerReceipt.model_validate(
                json.loads(str(receipt_row["receipt_json"]))
            )
        except (ValidationError, ValueError, TypeError) as exc:
            _fail(
                f"Task 4 producer receipt is malformed: "
                f"{expected.output_id}",
                exc,
            )
        repository._validate_task23_current_source_bindings(
            producer_receipt,
            executor=executor,
        )
        execution_row = _one(
            repository,
            executor,
            """
            SELECT * FROM paper_atlas_task23_execution_records
            WHERE source_atlas_version_id=? AND id=?
            """,
            (
                expected.source_atlas_version_id,
                expected.producer_execution_record_id,
            ),
        )
        if (
            execution_row is None
            or str(execution_row["status"]) != "completed"
            or not execution_row["record_json"]
        ):
            _fail(
                f"Task 4 producer execution is missing: "
                f"{expected.output_id}"
            )
        try:
            execution_record = (
                Task23ProducerExecutionRecord.model_validate(
                    json.loads(str(execution_row["record_json"]))
                )
            )
        except (ValidationError, ValueError, TypeError) as exc:
            _fail(
                f"Task 4 producer execution is malformed: "
                f"{expected.output_id}",
                exc,
            )
        authority = repository.validate_authority(executor)
        receipt_sha256 = content_sha256(
            producer_receipt.model_dump(mode="json")
        )
        execution_sha256 = content_sha256(
            execution_record.model_dump(mode="json")
        )
        if authority is None or (
            receipt_sha256 != expected.producer_receipt_sha256
            or receipt_sha256 != str(receipt_row["receipt_sha256"])
            or producer_receipt.signature_sha256
            != str(receipt_row["signature_sha256"])
            or producer_receipt.execution_record_id
            != str(receipt_row["execution_record_id"])
            or producer_receipt.execution_record_sha256
            != str(receipt_row["execution_record_sha256"])
            or producer_receipt.canonical_source_root_sha256
            != str(receipt_row["canonical_source_root_sha256"])
            or hmac_sha256(
                authority._signing_key,
                {
                    "issuer_id": authority.issuer_id,
                    "body": producer_receipt.unsigned_body(),
                },
            )
            != producer_receipt.signature_sha256
            or execution_sha256
            != expected.producer_execution_record_sha256
            or execution_sha256 != str(execution_row["record_sha256"])
            or execution_record.signature_sha256
            != str(execution_row["signature_sha256"])
            or execution_record.record_id != str(execution_row["id"])
            or execution_record.invocation_id
            != str(execution_row["invocation_id"])
            or execution_record.atlas_id
            != str(execution_row["atlas_id"])
            or execution_record.source_atlas_version_id
            != str(execution_row["source_atlas_version_id"])
            or execution_record.output_kind
            != str(execution_row["output_kind"])
            or execution_record.producer_kind
            != str(execution_row["producer_kind"])
            or execution_record.producer_version
            != str(execution_row["producer_version"])
            or execution_record.request_sha256
            != str(execution_row["request_sha256"])
            or execution_record.input_sha256
            != str(execution_row["input_sha256"])
            or execution_record.code_identity_sha256
            != str(execution_row["code_identity_sha256"])
            or execution_record.started_at
            != str(execution_row["started_at"])
            or execution_record.completed_at
            != str(execution_row["completed_at"])
            or hmac_sha256(
                authority._signing_key,
                {
                    "issuer_id": authority.issuer_id,
                    "body": execution_record.unsigned_body(),
                },
            )
            != execution_record.signature_sha256
            or producer_receipt.execution_record_id
            != expected.producer_execution_record_id
            or producer_receipt.execution_record_id
            != execution_record.record_id
            or producer_receipt.execution_record_sha256
            != expected.producer_execution_record_sha256
            or producer_receipt.execution_record_sha256
            != execution_sha256
            or producer_receipt.canonical_source_root_sha256
            != expected.canonical_source_root_sha256
            or producer_receipt.canonical_source_root_sha256
            != execution_record.canonical_source_root_sha256
            or producer_receipt.evidence_receipts
            != execution_record.evidence_receipts
            or producer_receipt.atlas_id != artifact.id
            or producer_receipt.source_atlas_version_id
            != records.dependency.seed_version_id
            or producer_receipt.output_kind != expected.kind
            or producer_receipt.canonical_payload_sha256
            != expected.payload_sha256
            or producer_receipt.dossier_id != artifact.dossier_id
            or producer_receipt.focal_paper_id
            != artifact.focal_paper_id
            or producer_receipt.privacy_scope != artifact.privacy_scope
            or producer_receipt.authority_issuer_id
            != str(row["authority_issuer_id"])
            or producer_receipt.authority_attestation_sha256
            != str(row["authority_attestation_sha256"])
            or execution_record.atlas_id != producer_receipt.atlas_id
            or execution_record.source_atlas_version_id
            != producer_receipt.source_atlas_version_id
            or execution_record.output_kind != producer_receipt.output_kind
            or execution_record.canonical_payload_sha256
            != producer_receipt.canonical_payload_sha256
        ):
            _fail(
                f"Task 4 producer provenance changed: "
                f"{expected.output_id}"
            )
        if resolved_refs != expected.object_refs:
            _fail(f"Task 4 object refs changed: {expected.output_id}")
        attestations.add(str(row["authority_attestation_sha256"]))
        for reference in resolved_refs:
            known[(reference.object_id, reference.content_sha256)] = (
                reference.kind
            )
    if attestations != {
        records.dependency.repository_attestation_sha256
    }:
        _fail("Task 4 repository attestation binding mismatch")
    return known


def _load_blueprints(
    repository: object,
    executor: Any,
    records: object,
    known: dict[tuple[str, str], str],
) -> None:
    for expected in records.dependency.experiment_blueprints:
        row = _one(
            repository,
            executor,
            "SELECT blueprint_json FROM experiment_blueprints WHERE id = ?",
            (expected.blueprint_id,),
        )
        try:
            stored = json.loads(str(row["blueprint_json"])) if row else None
            if (
                not isinstance(stored, dict)
                or stored.get("schema_version") != 2
                or stored.get("kind") != "strict_experiment_blueprint"
                or not isinstance(stored.get("blueprint"), dict)
            ):
                raise ValueError("not a strict blueprint")
            blueprint = blueprint_from_dict(dict(stored["blueprint"]))
        except (TypeError, ValueError, KeyError) as exc:
            _fail(
                f"Task 4 experiment dependency is malformed: "
                f"{expected.blueprint_id}",
                exc,
            )
        if blueprint.blueprint_sha256 != expected.blueprint_sha256:
            _fail(
                f"Task 4 experiment dependency changed: "
                f"{expected.blueprint_id}"
            )
        known[(expected.blueprint_id, expected.blueprint_sha256)] = (
            "experiment"
        )


def _selected_ids(
    records: object,
    known: dict[tuple[str, str], str],
) -> tuple[dict[tuple[str, str], object], dict[str, set[str]]]:
    selected = {
        (item.object_id, item.object_sha256): item
        for item in accepted_authoritative_refs(records)
    }
    if not set(selected).issubset(known):
        _fail("Task 4 accepted output references an unknown object")
    by_kind: dict[str, set[str]] = {}
    for key in selected:
        by_kind.setdefault(known[key], set()).add(key[0])
    return selected, by_kind


def _validate_exact_object_sets(
    artifact: PaperAtlasArtifact,
    seed: PaperAtlasArtifact,
    selected_ids: dict[str, set[str]],
) -> None:
    exact_sets = (
        (
            {item.id for item in artifact.nodes},
            {item.id for item in seed.nodes}
            | selected_ids.get("identity", set())
            | selected_ids.get("method_component", set()),
            "nodes",
        ),
        (
            {item.id for item in artifact.edges},
            {item.id for item in seed.edges}
            | selected_ids.get("lineage_edge", set())
            | selected_ids.get("relation", set()),
            "edges",
        ),
        (
            {item.id for item in artifact.novelty_deltas},
            {item.id for item in seed.novelty_deltas}
            | selected_ids.get("novelty", set()),
            "novelty",
        ),
        (
            {item.id for item in artifact.opportunity_hypotheses},
            {item.id for item in seed.opportunity_hypotheses}
            | selected_ids.get("opportunity", set()),
            "opportunities",
        ),
    )
    for actual, expected, label in exact_sets:
        if actual != expected:
            _fail(f"Task 4 {label} projection is not deterministic")


def _validate_experiments_and_gaps(
    artifact: PaperAtlasArtifact,
    seed: PaperAtlasArtifact,
    selected: dict[tuple[str, str], object],
    selected_ids: dict[str, set[str]],
) -> None:
    seed_experiments = {digest(dict(item)) for item in seed.experiment_paths}
    projected_blueprints: set[str] = set()
    for item in artifact.experiment_paths:
        if digest(dict(item)) in seed_experiments:
            continue
        try:
            projection = PortableExperimentProjection.model_validate(
                dict(item)
            )
        except (ValidationError, ValueError, TypeError) as exc:
            _fail("Task 4 experiment projection is not strict", exc)
        pair = (projection.blueprint_id, projection.blueprint_sha256)
        if pair not in selected:
            _fail("Task 4 experiment projection is not accepted")
        projected_blueprints.add(projection.blueprint_id)
    if projected_blueprints != selected_ids.get("experiment", set()):
        _fail("Task 4 experiment projection is incomplete")
    try:
        gaps = tuple(
            Task4GapRecord.model_validate(dict(item))
            for item in artifact.unresolved_gaps
        )
    except (ValidationError, ValueError, TypeError) as exc:
        _fail("Task 4 unresolved gaps are not strict records", exc)
    if any(
        item.status == "open" and item.severity in {"high", "critical"}
        for item in gaps
    ):
        _fail("Task 4 cannot persist with a high or critical open gap")


def validate_repository_projection(
    *,
    repository: object,
    executor: Any,
    artifact: PaperAtlasArtifact,
) -> None:
    try:
        records = parse_task4_projection_records(artifact)
    except (ValidationError, ValueError, TypeError) as exc:
        _fail(f"invalid Task 4 projection records: {exc}", exc)
    if records is None:
        return
    _validate_gates_and_attempts(records)
    seed = _load_seed(repository, executor, artifact, records)
    known = _load_analysis_objects(
        repository, executor, artifact, records
    )
    _load_blueprints(repository, executor, records, known)
    selected, selected_ids = _selected_ids(records, known)
    _validate_exact_object_sets(artifact, seed, selected_ids)
    _validate_experiments_and_gaps(
        artifact, seed, selected, selected_ids
    )


__all__ = ["validate_repository_projection"]
