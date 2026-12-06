from __future__ import annotations

import json
import time
import copy
from dataclasses import dataclass, field
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from getinfo.application.contracts import AnalysisInput, JsonObject, ProposalDraft
from getinfo.application.permissions import ApprovalRequired, Permission
from getinfo.application.research import ResearchApplication


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=512)
    intent: Literal["library", "graph_find", "global"] = "library"
    limit: int = Field(default=20, ge=1, le=100)


class NeighborhoodInput(ToolInput):
    entity_id: str
    include_history: bool = False
    include_candidates: bool = False
    include_hypotheses: bool = False
    max_hops: int = Field(default=1, ge=1, le=3)
    node_limit: int = Field(default=20, ge=1, le=100)


class DraftInput(ToolInput):
    draft: ProposalDraft


class StoreAnalysisInput(ToolInput):
    draft: AnalysisInput


class CaptureInput(ToolInput):
    source_id: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128)


class CompareInput(ToolInput):
    before_id: str
    after_id: str
    meaning: str = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class ToolOperation:
    name: str
    description: str
    input_type: type[BaseModel]
    invoke: Callable
    permission: Permission = Permission.AUTO


@dataclass
class RunAudit:
    id: str
    dataset: str
    provider: str
    model: str
    workflow_type: str = "research_tool_foundation"
    calls: list[JsonObject] = field(default_factory=list)
    object_refs: dict[str, JsonObject] = field(default_factory=dict)
    evidence_ids: set[str] = field(default_factory=set)
    source_refs: dict[str, JsonObject] = field(default_factory=dict)
    proposal_ids: list[str] = field(default_factory=list)
    analysis_ids: list[str] = field(default_factory=list)
    question_ids: set[str] = field(default_factory=set)
    started: float = field(default_factory=time.monotonic)

    def accessed(self, value, *, evidence_read=False) -> None:
        if isinstance(value, list):
            for v in value:
                self.accessed(v, evidence_read=evidence_read)
        elif isinstance(value, dict):
            if set(value) == {"id", "kind"}:
                self.object_refs[value["id"]] = value
            if "record" in value and "path" in value:
                self.source_refs[json.dumps(value, sort_keys=True)] = value
            if evidence_read and "source" in value and "scope" in value and "uses" in value:
                self.evidence_ids.add(value["id"])
            for item in value.values():
                self.accessed(item, evidence_read=evidence_read)

    def require_accessed(self, draft: JsonObject) -> None:
        if any(self.object_refs.get(o["id"]) != o for o in draft["objectRefs"]):
            raise PermissionError("proposal objects must have been accessed during this run")
        if not set(draft["evidenceIds"]) <= self.evidence_ids:
            raise PermissionError("proposal evidence must have been accessed during this run")
        if any(json.dumps(r, sort_keys=True) not in self.source_refs for r in draft["sourceRefs"]):
            raise PermissionError("proposal sources must have been accessed during this run")

    def finish(self, service: ResearchApplication, *, status: str, usage: JsonObject | None = None,
               error_type: str | None = None) -> JsonObject:
        record = {"id": self.id, "workflowType": self.workflow_type, "datasetClass": self.dataset,
                  "provider": self.provider, "model": self.model, "status": status,
                  "toolCalls": self.calls, "objectRefsAccessed": list(self.object_refs.values()),
                  "evidenceRefsAccessed": sorted(self.evidence_ids),
                  "sourceRefsAccessed": list(self.source_refs.values()),
                  "proposalIds": self.proposal_ids, "analysisArtifactIds": self.analysis_ids,
                  "questionIdsAccessed": sorted(self.question_ids),
                  "approvalState": "pending_approval" if self.proposal_ids else "not_requested",
                  "errors": [c["error"] for c in self.calls if c["status"] == "failed"] +
                            ([{"type": error_type}] if error_type else []),
                  "latencyMs": round((time.monotonic() - self.started) * 1000, 3), "usage": usage,
                  "recordedAt": service.journal.clock()}
        return service.record_audit(record)


class ResearchTools:
    """Same application operations as HTTP; no dynamic method/raw-storage dispatch."""

    approval_only = {
        "verify_candidate_change": Permission.REQUIRES_APPROVAL,
        "promote_approved_assertion": Permission.REQUIRES_APPROVAL,
        "promote_approved_relation": Permission.REQUIRES_APPROVAL,
        "save_research_question_thread": Permission.REQUIRES_APPROVAL,
        "merge_identity": Permission.ALWAYS_REQUIRES_APPROVAL,
        "split_identity": Permission.ALWAYS_REQUIRES_APPROVAL,
        "delete_artifact": Permission.ALWAYS_REQUIRES_APPROVAL,
    }

    def __init__(self, service: ResearchApplication, *, max_calls: int = 40):
        self.service = service
        self.max_calls = max_calls
        operations = [ToolOperation("search_library", "Search Matches, Related and Mentioned in separately.", SearchInput, service.search_library),
                      ToolOperation("get_local_neighborhood", "Bounded relationships; weak and historical items excluded by default.", NeighborhoodInput, service.get_local_neighborhood),
                      ToolOperation("capture_allowed_source", "Capture host-registered deterministic source, within limits; no arbitrary URL.", CaptureInput, service.capture_allowed_source, Permission.AUTO_WITH_LIMITS),
                      ToolOperation("compare_source_versions", "Compare observations; never changes a canonical fact.", CompareInput, service.compare_source_versions),
                      ToolOperation("list_candidate_changes", "Read pending monitored changes.", ToolInput, service.list_candidate_changes)]
        for name, argument, operation in (
            ("get_entity_snapshot", "entity_id", service.get_entity_snapshot),
            ("get_signals", "entity_id", service.get_signals),
            ("get_document_version", "version_id", service.get_document_version),
            ("get_repository_document", "document_id", service.get_repository_document),
            ("get_evidence", "evidence_id", service.get_evidence),
            ("get_research_question", "question_id", service.get_research_question),
            ("get_research_thread", "thread_id", service.get_research_thread),
            ("list_research_questions", "entity_id", service.list_research_questions),
            ("get_analysis_material", "entity_id", service.analysis_material),
            ("get_relation", "relation_id", service.get_relation)):
            type_ = create_model(name + "Input", __base__=ToolInput, **{argument: (str, ...)})
            operations.append(ToolOperation(name, "Retrieve source-bounded " + name.removeprefix("get_") + ".", type_, operation))
        self.operations = {op.name: op for op in operations}
        for suffix, kind in (("temporal_fact", "temporal_fact"), ("relation", "relation"),
                             ("research_question", "research_question"), ("tracking_source", "tracking_source"),
                             ("research_connection", "research_connection")):
            name = "propose_" + suffix
            self.operations[name] = ToolOperation(name, "Store a pending proposal, not canonical truth.", DraftInput,
                                                  lambda draft, kind=kind: service.propose(kind, draft))
        self.operations["store_analysis"] = ToolOperation("store_analysis", "Persist a source-bounded draft, not a formal report.", StoreAnalysisInput, lambda: None)

    def inventory(self) -> list[JsonObject]:
        safe = [{"name": op.name, "description": op.description, "permission": op.permission.value,
                 "canonicalMutation": False, "agentExposed": True,
                 "parameters": op.input_type.model_json_schema()} for op in self.operations.values()]
        return safe + [{"name": name, "permission": permission.value, "canonicalMutation": True,
                        "agentExposed": False, "approvalOrigin": "trusted_host_only"}
                       for name, permission in self.approval_only.items()]

    def invoke(self, name: str, arguments: JsonObject, audit: RunAudit):
        start = time.monotonic()
        call = {"name": name, "status": "failed", "inputs": {}, "datasetClass": self.service.dataset}
        try:
            if audit.dataset != self.service.dataset:
                raise PermissionError("run dataset mismatch")
            if len(audit.calls) >= self.max_calls:
                raise PermissionError("tool call budget exhausted")
            if name in self.approval_only:
                raise ApprovalRequired("approval capability is unavailable to the agent")
            op = self.operations.get(name)
            if op is None:
                raise PermissionError("tool not on allowlist")
            inputs = op.input_type.model_validate(arguments).model_dump()
            call["inputs"] = inputs
            staged = copy.deepcopy(audit)
            # One transaction covers the business operation, including failed draft writes.
            with self.service.journal.atomic():
                if name.startswith("propose_") or name == "store_analysis":
                    audit.require_accessed(inputs["draft"])
                if name == "store_analysis":
                    d = inputs["draft"]
                    result = self.service.store_analysis(audit.id, d["text"], d["objectRefs"], d["evidenceIds"], d["sourceRefs"])
                else:
                    result = op.invoke(**inputs)
                # Validate before releasing writes: a failed tool must not leave
                # an unreported proposal or non-JSON result behind.
                json.dumps(result, allow_nan=False)
                if name.startswith("propose_"):
                    if not isinstance(result, dict) or not isinstance(result.get("id"), str):
                        raise ValueError("proposal tool returned an invalid result")
                    if result != self.service.get_proposal(result["id"]):
                        raise ValueError("proposal tool returned an invalid persisted result")
                if name == "store_analysis":
                    if not isinstance(result, dict) or not isinstance(result.get("id"), str):
                        raise ValueError("analysis tool returned an invalid result")
                    if result != self.service.get_analysis(result["id"]):
                        raise ValueError("analysis tool returned an invalid persisted result")
                if not name.startswith("propose_") and name != "store_analysis":
                    staged.accessed(result, evidence_read=name in {"get_evidence", "get_analysis_material"})
                questions = ([result] if name == "get_research_question" else result if name == "list_research_questions"
                             else result["questions"] if name == "get_analysis_material" else [])
                for question in questions:
                    if question != self.service.get_research_question(question["id"]):
                        raise ValueError("question tool returned a noncanonical result")
                    staged.question_ids.add(question["id"])
                if name.startswith("propose_") and result["id"] not in staged.proposal_ids:
                    staged.proposal_ids.append(result["id"])
                if name == "store_analysis":
                    staged.analysis_ids.append(result["id"])
            for field_ in ("object_refs", "evidence_ids", "source_refs", "question_ids", "proposal_ids", "analysis_ids"):
                setattr(audit, field_, getattr(staged, field_))
            call.update(status="completed", result=result)
            return result
        except Exception as exc:
            call["error"] = {"type": type(exc).__name__}
            raise
        finally:
            call["latencyMs"] = round((time.monotonic() - start) * 1000, 3)
            audit.calls.append(call)
