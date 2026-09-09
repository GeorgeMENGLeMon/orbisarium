from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.integrity import content_sha256


_HEX_64 = r"^[a-f0-9]{64}$"
TASK23_PRODUCER_VERSION = "paper-atlas-task2-task3-result.v1"
TASK23_EXECUTION_VERSION = "paper-atlas-task2-task3-execution.v1"
_PRODUCER_BY_OUTPUT_KIND = {
    "identity_resolution": "task2.paper_identity_resolution",
    "lineage": "task2.lineage_analysis",
    "relations": "task3.relation_mining",
    "method_anatomy": "task3.method_anatomy",
    "novelty": "task3.novelty_analysis",
    "opportunities": "task3.opportunity_mining",
}


class _StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Task23EvidenceReceiptBinding(_StrictModel):
    evidence_id: str = Field(min_length=1)
    receipt_sha256: str = Field(pattern=_HEX_64)
    canonical_source_identity_sha256: str = Field(pattern=_HEX_64)


class Task23ProducerExecutionRecord(_StrictModel):
    record_id: str = Field(min_length=1)
    execution_version: str = Field(min_length=1)
    invocation_id: str = Field(min_length=1)
    producer_kind: str = Field(min_length=1)
    producer_version: str = Field(min_length=1)
    output_kind: str = Field(min_length=1)
    atlas_id: str = Field(min_length=1)
    source_atlas_version_id: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    privacy_scope: str = Field(min_length=1)
    request_sha256: str = Field(pattern=_HEX_64)
    input_sha256: str = Field(pattern=_HEX_64)
    code_identity_sha256: str = Field(pattern=_HEX_64)
    canonical_payload_sha256: str = Field(pattern=_HEX_64)
    evidence_receipts: tuple[Task23EvidenceReceiptBinding, ...] = Field(
        min_length=1
    )
    canonical_source_root_sha256: str = Field(pattern=_HEX_64)
    focal_identity_receipt_sha256: str = Field(pattern=_HEX_64)
    authority_issuer_id: str = Field(min_length=1)
    authority_attestation_sha256: str = Field(pattern=_HEX_64)
    started_at: str = Field(min_length=1)
    completed_at: str = Field(min_length=1)
    journal_sha256: str = Field(pattern=_HEX_64)
    signature_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def canonical_execution(self) -> "Task23ProducerExecutionRecord":
        expected_kind = _PRODUCER_BY_OUTPUT_KIND.get(self.output_kind)
        bindings = tuple(
            sorted(
                self.evidence_receipts,
                key=lambda item: item.evidence_id,
            )
        )
        expected_source_root = content_sha256(
            [item.model_dump(mode="json") for item in bindings]
        )
        if (
            self.execution_version != TASK23_EXECUTION_VERSION
            or expected_kind != self.producer_kind
            or self.producer_version != TASK23_PRODUCER_VERSION
            or bindings != self.evidence_receipts
            or len({item.evidence_id for item in bindings}) != len(bindings)
            or self.canonical_source_root_sha256 != expected_source_root
            or self.journal_sha256
            != content_sha256(
                self.model_dump(
                    mode="json",
                    exclude={"journal_sha256", "signature_sha256"},
                )
            )
        ):
            raise ValueError("Task 2/3 producer execution record is not canonical")
        return self

    def unsigned_body(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"signature_sha256"})


class Task23ProducerReceipt(_StrictModel):
    record_id: str = Field(min_length=1)
    producer_kind: str = Field(min_length=1)
    producer_version: str = Field(min_length=1)
    output_kind: str = Field(min_length=1)
    atlas_id: str = Field(min_length=1)
    source_atlas_version_id: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    privacy_scope: str = Field(min_length=1)
    canonical_payload_sha256: str = Field(pattern=_HEX_64)
    execution_record_id: str = Field(min_length=1)
    execution_record_sha256: str = Field(pattern=_HEX_64)
    canonical_source_root_sha256: str = Field(pattern=_HEX_64)
    evidence_receipts: tuple[Task23EvidenceReceiptBinding, ...] = Field(
        min_length=1
    )
    focal_identity_receipt_sha256: str = Field(pattern=_HEX_64)
    authority_issuer_id: str = Field(min_length=1)
    authority_attestation_sha256: str = Field(pattern=_HEX_64)
    signature_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def canonical_bindings(self) -> "Task23ProducerReceipt":
        expected_kind = _PRODUCER_BY_OUTPUT_KIND.get(self.output_kind)
        bindings = tuple(
            sorted(
                self.evidence_receipts,
                key=lambda item: item.evidence_id,
            )
        )
        if (
            expected_kind != self.producer_kind
            or self.producer_version != TASK23_PRODUCER_VERSION
            or bindings != self.evidence_receipts
            or len({item.evidence_id for item in bindings}) != len(bindings)
        ):
            raise ValueError("Task 2/3 producer receipt is not canonical")
        return self

    def unsigned_body(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"signature_sha256"})


def producer_kind_for_output(output_kind: str) -> str:
    try:
        return _PRODUCER_BY_OUTPUT_KIND[output_kind]
    except KeyError as exc:
        raise ValueError("unsupported Task 2/3 output kind") from exc


__all__ = [
    "TASK23_EXECUTION_VERSION",
    "TASK23_PRODUCER_VERSION",
    "Task23EvidenceReceiptBinding",
    "Task23ProducerExecutionRecord",
    "Task23ProducerReceipt",
    "producer_kind_for_output",
]
