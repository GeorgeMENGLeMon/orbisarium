from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

from jsonschema import Draft202012Validator
from pydantic import BaseModel

from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    PaperAtlasOperationName,
    digest,
)
from getinfo.paper_atlas.operation_models import (
    OPERATION_PAYLOAD_MODELS,
    OperationEnvelope,
    operation_envelope_model,
)
from getinfo.utils import load_data


PayloadT = TypeVar("PayloadT", bound=BaseModel)
DEFAULT_CONTRACTS_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "paper-atlas-contracts.yaml"
)


@dataclass(frozen=True)
class OperationSpec(Generic[PayloadT]):
    name: PaperAtlasOperationName
    contract_version: str
    payload_model: type[PayloadT]
    allowed_statuses: frozenset[str]
    allows_investigation: bool

    @property
    def envelope_model(self) -> type[OperationEnvelope[PayloadT]]:
        return operation_envelope_model(self.name)  # type: ignore[return-value]

    @property
    def json_schema(self) -> dict[str, object]:
        schema = self.envelope_model.model_json_schema()
        Draft202012Validator.check_schema(schema)
        return schema

    @property
    def schema_sha256(self) -> str:
        return digest(self.json_schema)


def _spec(
    name: PaperAtlasOperationName,
    *,
    allows_investigation: bool = False,
) -> OperationSpec[BaseModel]:
    return OperationSpec(
        name=name,
        contract_version="2",
        payload_model=OPERATION_PAYLOAD_MODELS[name],
        allowed_statuses=frozenset(
            {
                "completed",
                "completed_with_gaps",
                "needs_more_context",
                "blocked_missing_evidence",
            }
        ),
        allows_investigation=allows_investigation,
    )


OPERATION_SPECS: tuple[OperationSpec[BaseModel], ...] = tuple(
    _spec(
        name,
        allows_investigation=name
        in {"missing_evidence_search", "targeted_research"},
    )
    for name in MANDATORY_OPERATIONS
)
SPEC_BY_NAME = {item.name: item for item in OPERATION_SPECS}


@dataclass(frozen=True)
class OperationInstruction:
    name: PaperAtlasOperationName
    contract_version: str
    instruction: str
    instruction_sha256: str


def load_operation_instructions(
    path: str | Path = DEFAULT_CONTRACTS_PATH,
) -> dict[PaperAtlasOperationName, OperationInstruction]:
    data = load_data(path)
    if data.get("schema_version") != 2:
        raise ValueError("Paper Atlas operation contracts require schema version 2")
    raw = data.get("operations")
    if not isinstance(raw, dict) or tuple(raw) != MANDATORY_OPERATIONS:
        raise ValueError("Paper Atlas operation order must exactly match registry")
    instructions: dict[PaperAtlasOperationName, OperationInstruction] = {}
    for spec in OPERATION_SPECS:
        value = raw.get(spec.name)
        if not isinstance(value, dict) or set(value) != {
            "contract_version",
            "instruction",
        }:
            raise ValueError(f"invalid operation contract record: {spec.name}")
        version = str(value["contract_version"])
        instruction = str(value["instruction"]).strip()
        if version != spec.contract_version or not instruction:
            raise ValueError(f"operation contract version mismatch: {spec.name}")
        instructions[spec.name] = OperationInstruction(
            name=spec.name,
            contract_version=version,
            instruction=instruction,
            instruction_sha256=digest(instruction),
        )
    return instructions


__all__ = [
    "DEFAULT_CONTRACTS_PATH",
    "OPERATION_SPECS",
    "OperationInstruction",
    "OperationSpec",
    "SPEC_BY_NAME",
    "load_operation_instructions",
]
