from __future__ import annotations

from typing import Annotated, Any, Literal, Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_serializer

JsonObject = dict[str, Any]
Dataset = Literal["grounded", "synthetic"]
SearchIntent = Literal["library", "graph_find", "global"]
ProposalKind = Literal["temporal_fact", "relation", "research_question", "tracking_source", "research_connection"]


class ObjectRef(TypedDict):
    id: str
    kind: str


class ResearchReadService(Protocol):
    """Return the frozen JSON DTOs; do not create provider-specific domain types."""
    dataset: Dataset

    def find_entity(self, query: str, limit: int = 20) -> list[JsonObject]: ...
    def get_entity_snapshot(self, entity_id: str) -> JsonObject: ...
    def search_library(self, query: str, intent: SearchIntent = "library", limit: int = 20) -> JsonObject: ...
    def get_local_neighborhood(self, entity_id: str, *, include_history: bool = False,
                               include_candidates: bool = False, include_hypotheses: bool = False,
                               max_hops: int = 1, node_limit: int = 20) -> JsonObject: ...
    def get_signal(self, signal_id: str) -> JsonObject: ...
    def get_research_question(self, question_id: str) -> JsonObject: ...
    def get_research_thread(self, thread_id: str) -> JsonObject: ...
    def get_document_version(self, version_id: str) -> JsonObject: ...
    def get_evidence(self, evidence_id: str) -> JsonObject: ...


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReferenceInput(StrictInput):
    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)


class RevisionInput(StrictInput):
    id: str = Field(min_length=1)
    revision: int = Field(ge=1)


class DateInput(StrictInput):
    value: str = Field(min_length=1)
    precision: Literal["timestamp", "day", "month", "year"]


class SourcePointerInput(StrictInput):
    record: str
    path: str
    transform: str = ""


class ReferenceObjectInput(StrictInput):
    kind: Literal["reference"]
    ref: ReferenceInput


class ValueObjectInput(StrictInput):
    kind: Literal["value"]
    value: str | int | float | bool


class VerificationInput(StrictInput):
    state: Literal["candidate", "supported", "disputed", "unresolved", "refuted"]
    basis: Literal["source_bound", "catalogue_assignment", "not_reviewed", "fictional_case"]
    rationale: str
    assessedOn: DateInput | None
    independentCorroboration: Literal["not_assessed", "none", "present"]


class AssertionDraftInput(StrictInput):
    """Command input guard matching frozen AssertionView, not a new stored model."""
    id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    subject: ReferenceInput
    predicate: str = Field(min_length=1)
    object: Annotated[ReferenceObjectInput | ValueObjectInput, Field(discriminator="kind")]
    qualifiers: dict[str, str | int | float | bool]
    epistemicCategory: Literal["factual", "semantic", "research_hypothesis"]
    validFrom: DateInput | None
    validTo: DateInput | None
    intervalConvention: Literal["half_open", "source_unspecified", "not_applicable"]
    publishedAt: DateInput | None
    observedAt: DateInput | None
    recordedAt: DateInput | None
    evidenceIds: list[str] = Field(max_length=50)
    verification: VerificationInput
    supersedes: RevisionInput | None
    revisionAction: Literal["assertion", "correction", "retraction", "supersession"]
    revisionReason: str | None
    asOf: DateInput
    freshness: Literal["unknown", "historical", "recent_observation"]
    origin: Literal["repository_snapshot", "repository_derived", "external_primary_source", "synthetic_contract_case"]
    provenance: dict[str, list[SourcePointerInput]]


class ProposalDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=12000)
    objectRefs: list[dict[str, str]] = Field(min_length=1, max_length=20)
    evidenceIds: list[str] = Field(default_factory=list, max_length=50)
    sourceRefs: list[dict[str, str]] = Field(default_factory=list, max_length=100)
    rationale: str = Field(min_length=1, max_length=12000)
    answerCriteria: str | None = None
    nextInvestigation: str | None = None
    assertion: AssertionDraftInput | None = None
    sourceUrl: str | None = None
    falsification: str | None = None

    @field_serializer("assertion")
    def assertion_json(self, value):
        if value is None:
            return value
        return value.model_dump(exclude_unset=True)


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=30000)
    objectRefs: list[dict[str, str]] = Field(min_length=1, max_length=20)
    evidenceIds: list[str] = Field(default_factory=list, max_length=50)
    sourceRefs: list[dict[str, str]] = Field(default_factory=list, max_length=100)
