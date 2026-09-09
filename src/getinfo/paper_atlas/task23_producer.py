from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import threading
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from getinfo.paper_atlas.analysis_provenance import (
    TASK23_PRODUCER_VERSION,
    Task23ProducerReceipt,
    producer_kind_for_output,
)
from getinfo.paper_atlas.dependencies import (
    PaperAtlasAnalysisOutputKind,
    Task23Output,
    analysis_output_kind,
)
from getinfo.paper_atlas.integrity import content_sha256
from getinfo.paper_atlas.lineage import LineageBuilder
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from getinfo.paper_atlas.production_capabilities import (
    _task23_execution_capability,
)
from getinfo.paper_atlas.relations import RelationMiner
from getinfo.paper_atlas.resolver import PaperIdentityResolver

if TYPE_CHECKING:
    from getinfo.paper_atlas.authority import RepositoryPaperAuthority
    from getinfo.paper_atlas.repository import PaperAtlasRepository


_Producer = Callable[[Mapping[str, object], "RepositoryPaperAuthority"], Task23Output]


def _mapping(value: object, *, field_name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"Task 2/3 producer {field_name} must be a mapping")
    return {str(key): item for key, item in value.items()}


def _mappings(value: object, *, field_name: str) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TypeError(f"Task 2/3 producer {field_name} must be a sequence")
    result: list[Mapping[str, Any]] = []
    for item in value:
        if not isinstance(item, Mapping):
            raise TypeError(
                f"Task 2/3 producer {field_name} items must be mappings"
            )
        result.append({str(key): nested for key, nested in item.items()})
    return tuple(result)


def _strings(value: object, *, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TypeError(f"Task 2/3 producer {field_name} must be a sequence")
    return tuple(str(item) for item in value if str(item).strip())


def _text(payload: Mapping[str, object], field_name: str) -> str:
    value = str(payload.get(field_name) or "").strip()
    if not value:
        raise ValueError(f"Task 2/3 producer requires {field_name}")
    return value


def _produce_identity(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    return PaperIdentityResolver(authority=authority).resolve(
        _mappings(payload.get("records"), field_name="records"),
        evidence=authority,
        dossier_id=(
            str(payload["dossier_id"]) if payload.get("dossier_id") else None
        ),
        privacy_scope=(
            str(payload["privacy_scope"])
            if payload.get("privacy_scope")
            else None
        ),
    )


def _produce_lineage(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    return LineageBuilder().build(
        _text(payload, "focal_paper_id"),
        _mappings(payload.get("papers"), field_name="papers"),
        _mappings(payload.get("relations"), field_name="relations"),
        authority,
        dossier_id=_text(payload, "dossier_id"),
        privacy_scope=_text(payload, "privacy_scope"),
    )


def _produce_relations(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    return RelationMiner(authority=authority).mine(
        _mapping(payload.get("corpus"), field_name="corpus"),
        _text(payload, "focal_id"),
    )


def _produce_method_anatomy(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    return MethodAnatomyExtractor(authority=authority).extract(
        _text(payload, "paper_id"),
        _mappings(payload.get("chunks"), field_name="chunks"),
        dossier_id=_text(payload, "dossier_id"),
        privacy_scope=_text(payload, "privacy_scope"),
    )


def _produce_novelty(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    relation_ids_raw = payload.get("neighbor_relation_receipt_ids")
    relation_ids = (
        {
            str(key): str(value)
            for key, value in _mapping(
                relation_ids_raw,
                field_name="neighbor_relation_receipt_ids",
            ).items()
        }
        if relation_ids_raw is not None
        else None
    )
    return NoveltyAnalyzer(authority=authority).compare(
        _text(payload, "focal_id"),
        _strings(payload.get("neighbor_ids"), field_name="neighbor_ids"),
        _mappings(payload.get("chunks"), field_name="chunks"),
        dossier_id=_text(payload, "dossier_id"),
        privacy_scope=_text(payload, "privacy_scope"),
        neighbor_relation_receipt_ids=relation_ids,
    )


def _produce_opportunities(
    payload: Mapping[str, object],
    authority: "RepositoryPaperAuthority",
) -> Task23Output:
    as_of_raw = _text(payload, "as_of")
    as_of = dt.datetime.fromisoformat(as_of_raw.replace("Z", "+00:00"))
    evidence_raw = payload.get("evidence")
    evidence = (
        None
        if evidence_raw is None
        else _mappings(evidence_raw, field_name="evidence")
    )
    return OpportunityAnalyzer(authority=authority).mine(
        _mappings(payload.get("candidates"), field_name="candidates"),
        structural_evidence=_mappings(
            payload.get("structural_evidence", ()),
            field_name="structural_evidence",
        ),
        evidence=evidence,
        dossier_id=_text(payload, "dossier_id"),
        privacy_scope=_text(payload, "privacy_scope"),
        as_of=as_of,
    )


@dataclass(frozen=True)
class _Task23ProducerDefinition:
    output_kind: PaperAtlasAnalysisOutputKind
    execute: _Producer
    implementation_types: tuple[type[object], ...]

    @property
    def producer_kind(self) -> str:
        return producer_kind_for_output(self.output_kind.value)

    @property
    def producer_version(self) -> str:
        return TASK23_PRODUCER_VERSION

    def code_identity_sha256(self) -> str:
        source_files = {
            Path(__file__).resolve(),
            *(
                Path(source).resolve()
                for implementation in self.implementation_types
                if (source := inspect.getsourcefile(implementation)) is not None
            ),
        }
        return content_sha256(
            {
                "schema": "paper-atlas.task23-code-identity.v2",
                "output_kind": self.output_kind.value,
                "producer_kind": self.producer_kind,
                "producer_version": self.producer_version,
                "adapter_qualname": self.execute.__qualname__,
                "source_files": [
                    {
                        "name": path.name,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                    for path in sorted(source_files)
                ],
            }
        )


@dataclass(frozen=True)
class _Task23ProducerRegistrySeal:
    registry: Mapping[
        PaperAtlasAnalysisOutputKind,
        _Task23ProducerDefinition,
    ]
    definition_fingerprints: tuple[
        tuple[str, str, str, int, tuple[int, ...], str],
        ...,
    ]


def _definition_fingerprint(
    definition: _Task23ProducerDefinition,
) -> tuple[str, str, str, int, tuple[int, ...], str]:
    return (
        definition.output_kind.value,
        definition.producer_kind,
        definition.producer_version,
        id(definition.execute),
        tuple(id(item) for item in definition.implementation_types),
        definition.code_identity_sha256(),
    )


def _registry_fingerprints(
    registry: Mapping[
        PaperAtlasAnalysisOutputKind,
        _Task23ProducerDefinition,
    ],
) -> tuple[tuple[str, str, str, int, tuple[int, ...], str], ...]:
    return tuple(
        _definition_fingerprint(registry[kind])
        for kind in sorted(registry, key=lambda item: item.value)
    )


def _deployed_producer_registry() -> Mapping[
    PaperAtlasAnalysisOutputKind,
    _Task23ProducerDefinition,
]:
    definitions = (
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.IDENTITY_RESOLUTION,
                _produce_identity,
                (PaperIdentityResolver,),
            ),
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.LINEAGE,
                _produce_lineage,
                (LineageBuilder,),
            ),
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.RELATIONS,
                _produce_relations,
                (RelationMiner,),
            ),
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.METHOD_ANATOMY,
                _produce_method_anatomy,
                (MethodAnatomyExtractor,),
            ),
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.NOVELTY,
                _produce_novelty,
                (NoveltyAnalyzer, MethodAnatomyExtractor),
            ),
            _Task23ProducerDefinition(
                PaperAtlasAnalysisOutputKind.OPPORTUNITIES,
                _produce_opportunities,
                (OpportunityAnalyzer,),
            ),
    )
    return MappingProxyType(
        {definition.output_kind: definition for definition in definitions}
    )


_PRODUCERS = _deployed_producer_registry()
_REGISTRY_LOCK = threading.RLock()
_EXECUTOR_REGISTRIES: weakref.WeakKeyDictionary[
    object,
    _Task23ProducerRegistrySeal,
] = weakref.WeakKeyDictionary()


def _register_executor_registry(
    executor: object,
    registry: Mapping[
        PaperAtlasAnalysisOutputKind,
        _Task23ProducerDefinition,
    ],
) -> None:
    with _REGISTRY_LOCK:
        if executor in _EXECUTOR_REGISTRIES:
            raise RuntimeError("Task 2/3 executor registry is already sealed")
        _EXECUTOR_REGISTRIES[executor] = _Task23ProducerRegistrySeal(
            registry=registry,
            definition_fingerprints=_registry_fingerprints(registry),
        )


def _require_executor_registry(
    executor: object,
    registry: object,
) -> Mapping[PaperAtlasAnalysisOutputKind, _Task23ProducerDefinition]:
    with _REGISTRY_LOCK:
        seal = _EXECUTOR_REGISTRIES.get(executor)
    if (
        seal is None
        or seal.registry is not registry
        or seal.definition_fingerprints != _registry_fingerprints(seal.registry)
    ):
        raise RuntimeError("Task 2/3 executor registry seal mismatch")
    return seal.registry


class Task23ProducerExecutor:
    """Execute only the deployed Task 2/3 producer registry."""

    __slots__ = ("_repository", "_capability", "_registry", "__weakref__")

    def __init__(self, *, repository: "PaperAtlasRepository") -> None:
        self._repository = repository
        self._capability = _task23_execution_capability()
        self._registry = _deployed_producer_registry()
        _register_executor_registry(self, self._registry)

    def execute_and_register(
        self,
        *,
        invocation_id: str,
        atlas_id: str,
        source_atlas_version_id: str,
        output_kind: PaperAtlasAnalysisOutputKind,
        input_payload: object,
    ) -> object:
        registry = _require_executor_registry(self, self._registry)
        definition = registry.get(output_kind)
        if definition is None:
            raise ValueError(f"unregistered Task 2/3 producer: {output_kind.value}")
        payload = _mapping(input_payload, field_name="input_payload")
        code_identity_sha256 = definition.code_identity_sha256()
        request_payload = {
            "invocation_id": invocation_id,
            "atlas_id": atlas_id,
            "source_atlas_version_id": source_atlas_version_id,
            "output_kind": output_kind.value,
            "producer_kind": definition.producer_kind,
            "producer_version": definition.producer_version,
            "code_identity_sha256": code_identity_sha256,
        }
        execution_record_id = (
            self._repository._begin_task23_producer_execution(
                capability=self._capability,
                invocation_id=invocation_id,
                atlas_id=atlas_id,
                source_atlas_version_id=source_atlas_version_id,
                output_kind=output_kind.value,
                producer_kind=definition.producer_kind,
                producer_version=definition.producer_version,
                request_sha256=content_sha256(request_payload),
                input_sha256=content_sha256(payload),
                code_identity_sha256=code_identity_sha256,
            )
        )
        try:
            authority = self._repository.validate_authority()
            if authority is None:
                raise RuntimeError("Task 2/3 producer repository authority is unavailable")
            output = definition.execute(payload, authority)
            if analysis_output_kind(output) != output_kind:
                raise ValueError("Task 2/3 producer returned the wrong output kind")
            producer_receipt: Task23ProducerReceipt = (
                self._repository._complete_task23_producer_execution(
                    capability=self._capability,
                    source_atlas_version_id=source_atlas_version_id,
                    execution_record_id=execution_record_id,
                    output=output,
                )
            )
            stored_output = self._repository.register_analysis_output(
                atlas_id=atlas_id,
                source_atlas_version_id=source_atlas_version_id,
                output=output,
                producer_receipt=producer_receipt,
            )
        except Exception as exc:
            self._repository._fail_task23_producer_execution(
                capability=self._capability,
                source_atlas_version_id=source_atlas_version_id,
                execution_record_id=execution_record_id,
                error_type=type(exc).__name__,
            )
            raise
        return stored_output


__all__ = ["Task23ProducerExecutor"]
