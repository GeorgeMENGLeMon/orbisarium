from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    ProviderUsage,
)
from getinfo.harness.contracts import (
    ContextEnvelope,
    ExecutionPermit,
    Observation,
    ToolCallRequest,
    ToolCallResult,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.paper_atlas.contracts import (
    CriticalNegativeSearchReceipt,
    DependencyArtifactReceipt,
    PaperAtlasBuildInputs,
    PaperAtlasInvestigationReceipt,
    PaperAtlasOperationName,
    PaperAtlasPolicy,
    digest,
)
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PaperAtlasArtifact,
    PaperNode,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"
KEY = b"paper-atlas-task-four-integrity-key!!"
OPERATION_PAYLOAD_FIELDS: dict[str, tuple[str, ...]] = {
    "paper_walkthrough": ("problem", "mechanism", "evaluation", "limitations"),
    "nearest_neighbor_search": ("neighbors",),
    "ancestry_analysis": ("ancestors", "descendants"),
    "competing_route_analysis": ("routes",),
    "missing_evidence_search": ("evidence_audit",),
    "novelty_analysis": ("novelty_deltas",),
    "skeptical_critique": ("gate_decision",),
    "targeted_research": ("research_round",),
    "opportunity_analysis": ("opportunities",),
    "experiment_compilation": ("experiments",),
    "synthesis": ("synthesis",),
}


class FakeClock:
    def __init__(self, value: float = 100.0) -> None:
        self.value = value
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self.value

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.value += seconds


class FakeDriver:
    def __init__(
        self,
        *,
        provider: str = "fixture",
        model: str = "gpt-5.6-pro-fixture",
        health: str = "available",
        malformed_operation: str | None = None,
        foreign_evidence_operation: str | None = None,
        graph_update_operation: str | None = None,
        targeted_first_round_child: bool = False,
        critical_contradiction_operation: str | None = None,
        persistent_targeted_gap: bool = False,
        response_model_override: str | None = None,
        fail_after_calls: int | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.health = health
        self.malformed_operation = malformed_operation
        self.foreign_evidence_operation = foreign_evidence_operation
        self.graph_update_operation = graph_update_operation
        self.targeted_first_round_child = targeted_first_round_child
        self.critical_contradiction_operation = critical_contradiction_operation
        self.persistent_targeted_gap = persistent_targeted_gap
        self.response_model_override = response_model_override
        self.fail_after_calls = fail_after_calls
        self.calls = 0
        self.requests: list[ModelRequest] = []
        self.operation_calls: Counter[str] = Counter()
        self._lock = threading.Lock()
        self.last_response: ModelResponse | None = None

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider=self.provider,
            model=self.model,
            reasoning_tier="xhigh",
            structured_output=True,
            context_tokens=200_000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            self.provider,
            self.model,
            self.health,  # type: ignore[arg-type]
            "2026-07-11T00:00:00Z",
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            self.provider,
            self.model,
            100,
            100,
            0.01,
            "exact",
            "fixture",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        operation = request.agent_id.removeprefix("paper_atlas.")
        with self._lock:
            self.calls += 1
            call_number = self.calls
            self.requests.append(request)
            self.operation_calls[operation] += 1
        if self.fail_after_calls is not None and call_number > self.fail_after_calls:
            return ModelResponse(
                "failed",
                self.provider,
                self.model,
                error_type="provider_failure",
            )
        if operation == self.malformed_operation:
            output: dict[str, Any] = {
                "status": "completed",
                "summary": "Malformed nested result",
                "citations": ["ev-abstract"],
                "payload": {"operation_id": operation},
            }
        else:
            nested_evidence_id = (
                "ev-outside"
                if operation == self.foreign_evidence_operation
                else "ev-abstract"
            )
            citation_id = "ev-abstract"
            graph_updates: list[dict[str, Any]] = []
            child_workflow_requests: list[dict[str, Any]] = []
            missing_evidence: list[str] = []
            contradictions: list[dict[str, Any]] = []
            declared_evidence_ids = [nested_evidence_id, "ev-results"]
            if operation == self.critical_contradiction_operation:
                declared_evidence_ids = [
                    "ev-abstract",
                    "ev-method",
                    "ev-results",
                ]
                contradictions.append(
                    {
                        "contradiction_id": "critical-result-conflict",
                        "statement": "The reported mechanism conflicts with the method evidence.",
                        "evidence_ids": ["ev-abstract", "ev-method"],
                        "critical": True,
                    }
                )
            if (
                operation == "targeted_research"
                and self.targeted_first_round_child
                and self.operation_calls[operation] == 1
            ):
                child_workflow_requests.append(
                    {
                        "request_id": "targeted-child-1",
                        "objective": "Find an independent external evaluation.",
                        "query": "focal paper independent external evaluation",
                        "evidence_ids": ["ev-abstract"],
                        "expected_evidence_kind": "document_chunk",
                        "critical_gap_ids": ["critical:external_eval"],
                    }
                )
                missing_evidence.append("critical:external_eval")
            elif operation == "targeted_research" and self.persistent_targeted_gap:
                missing_evidence.append("critical:unresolved_external_eval")
            if operation == self.graph_update_operation:
                graph_updates.append(
                    {
                        "update_id": "rejected-opportunity",
                        "update_type": "node",
                        "claim_type": "hypothesis",
                        "confidence": 0.8,
                        "evidence_ids": [nested_evidence_id],
                        "payload": {
                            "id": "opportunity-rejected",
                            "label": "Rejected opportunity",
                            "node_type": "opportunity",
                            "claim_type": "hypothesis",
                            "confidence": 0.8,
                            "evidence_ids": [nested_evidence_id],
                            "discovery_method": "model_hypothesis",
                        },
                    }
                )
            output = {
                "status": "completed",
                "summary": f"Grounded {operation}",
                "citations": [citation_id],
                "payload": {
                    "operation_id": operation,
                    "status": "completed",
                    "claims": [],
                    "evidence_ids": declared_evidence_ids,
                    "uncertainty": [],
                    "missing_evidence": missing_evidence,
                    "contradictions": contradictions,
                    "graph_updates": graph_updates,
                    "child_workflow_requests": child_workflow_requests,
                    "operation_payload": {
                        "round": self.operation_calls[operation],
                        **{
                            field: [] if field.endswith("s") else "fixture"
                            for field in OPERATION_PAYLOAD_FIELDS[operation]
                        },
                    },
                },
            }
        response = ModelResponse(
            "completed",
            self.provider,
            self.response_model_override or self.model,
            output=output,
            usage=ProviderUsage(
                request_id=f"provider-{call_number}",
                input_tokens=100,
                output_tokens=100,
                provider_reported_cost_usd=0.01,
            ),
        )
        self.last_response = response
        return response

    def record_health(self, response: ModelResponse) -> None:
        del response

    def recover(self, *, call_id: str) -> ModelResponse | None:
        del call_id
        return self.last_response


class OneShotCrash:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.fired = False

    def __call__(self, stage: str, call_id: str) -> None:
        del call_id
        if stage == self.stage and not self.fired:
            self.fired = True
            raise SystemExit(stage)


class NullBroker:
    def execute(
        self,
        *,
        request: ToolCallRequest,
        permit: ExecutionPermit,
        context: ContextEnvelope,
    ) -> ToolCallResult:
        del permit, context
        raise AssertionError(f"unexpected tool call: {request.tool_name}")


@dataclass(frozen=True)
class FakeInvestigationResult:
    observations: tuple[Observation, ...]
    receipt: PaperAtlasInvestigationReceipt


class FakeInvestigationPort:
    def __init__(self) -> None:
        self.calls = 0

    def execute(
        self,
        *,
        request,
        dossier_id: str,
        operation_key: str,
    ) -> FakeInvestigationResult:
        self.calls += 1
        evidence_id = f"ev-investigation-{self.calls}"
        observation = Observation(
            dossier_id,
            f"obs-investigation-{self.calls}",
            (evidence_id,),
            f"chunk-investigation-{self.calls}",
            "Independent evaluation evidence discovered by bounded search.",
            "https://independent.example/evaluation",
        )
        receipt = PaperAtlasInvestigationReceipt.create(
            request_id=request.request_id,
            operation_key=operation_key,
            status="completed",
            new_evidence_ids=(evidence_id,),
            capture_receipt_sha256s=(
                digest(
                    {
                        "evidence_id": evidence_id,
                        "source_ref": observation.source_ref,
                        "kind": "authoritative_fixture_capture",
                    }
                ),
            ),
            resolved_gap_ids=request.critical_gap_ids,
            high_confidence_relation_count=0,
            novel_claim_count=0,
            contradiction_count=0,
            experiment_changing_evidence_count=0,
        )
        return FakeInvestigationResult((observation,), receipt)


class FakeInputPort:
    def __init__(self, inputs: PaperAtlasBuildInputs) -> None:
        self.inputs = inputs
        self.calls = 0

    def load(self, dossier_id: str, focal_paper_id: str) -> PaperAtlasBuildInputs:
        self.calls += 1
        assert dossier_id == self.inputs.seed_atlas.dossier_id
        assert focal_paper_id == self.inputs.seed_atlas.focal_paper_id
        return self.inputs


class FakeRepository:
    def __init__(self) -> None:
        self.saved: list[PaperAtlasArtifact] = []
        self._lock = threading.Lock()

    def save(self, artifact: PaperAtlasArtifact) -> object:
        with self._lock:
            self.saved.append(artifact)
        return type(
            "Version",
            (),
            {
                "id": f"{artifact.id}:v{len(self.saved)}",
                "content_sha256": artifact_content_sha256(artifact),
            },
        )()


def artifact_content_sha256(artifact: PaperAtlasArtifact) -> str:
    import hashlib

    payload = artifact.model_dump(
        mode="json",
        exclude={"edges": {"__all__": {"visual_style"}}},
    )
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def seed_atlas() -> PaperAtlasArtifact:
    return PaperAtlasArtifact.model_validate_json(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )


def current_seed_atlas() -> PaperAtlasArtifact:
    return PaperAtlasArtifact(
        id="atlas-builder-current-fixture",
        schema_version=PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
        dossier_id="dossier-paper",
        focal_paper_id="paper-focus",
        privacy_scope="public",
        nodes=(
            PaperNode(
                id="paper-focus",
                label="Verifier-Guided Search for Reliable Research Agents",
                node_type="paper",
                claim_type="fact",
                confidence=0.98,
                evidence_ids=("ev-abstract",),
                discovery_method="paper_record",
                entity_id="paper-focus",
                document_id="document-builder-source",
            ),
        ),
        edges=(),
        clusters=(),
        taxonomy={},
        layouts={},
        novelty_deltas=(),
        unresolved_gaps=(),
        opportunity_hypotheses=(),
        experiment_paths=(),
        explanatory_assets=(),
        evidence_coverage=1.0,
        build_receipts=(),
        review_receipts=(),
        created_at="2026-07-27T00:00:00Z",
    )


def dependency_receipts(
    *,
    unresolved_identity_ids: tuple[str, ...] = (),
    rejected_opportunity_ids: tuple[str, ...] = (),
) -> tuple[DependencyArtifactReceipt, ...]:
    kinds = (
        "identity_resolution",
        "lineage",
        "relations",
        "novelty",
        "opportunities",
        "experiments",
    )
    return tuple(
        DependencyArtifactReceipt(
            dependency_type=kind,
            artifact_id=f"{kind}-artifact",
            artifact_sha256=f"{index + 1:x}" * 64,
            status="completed_validated",
            unresolved_ids=(
                unresolved_identity_ids
                if kind == "identity_resolution"
                else ()
            ),
            rejected_ids=(
                rejected_opportunity_ids
                if kind == "opportunities"
                else ()
            ),
        )
        for index, kind in enumerate(kinds)
    )


def build_inputs(
    *,
    seed: PaperAtlasArtifact | None = None,
    critical_chunks: dict[str, str] | None = None,
    unresolved_identity_ids: tuple[str, ...] = (),
    rejected_opportunity_ids: tuple[str, ...] = (),
    negative_search_receipts: tuple[CriticalNegativeSearchReceipt, ...] = (),
) -> PaperAtlasBuildInputs:
    return PaperAtlasBuildInputs(
        seed_atlas=seed or current_seed_atlas(),
        dependency_receipts=dependency_receipts(
            unresolved_identity_ids=unresolved_identity_ids,
            rejected_opportunity_ids=rejected_opportunity_ids,
        ),
        critical_chunk_ids=critical_chunks
        or {
            "abstract_problem": "chunk-abstract",
            "method_architecture": "chunk-method",
            "evaluation_results": "chunk-results",
            "limitations": "chunk-limitations",
        },
        critical_negative_search_receipts=negative_search_receipts,
    )


def blackboard(
    path: Path,
    *,
    source_count: int = 2,
    include_method: bool = True,
    include_results: bool = True,
    include_limitations: bool = True,
) -> ResearchBlackboard:
    board = ResearchBlackboard(path)
    rows = [
        (
            "obs-abstract",
            "ev-abstract",
            "chunk-abstract",
            "Problem and abstract evidence.",
            "https://papers.example/focal",
        ),
        (
            "obs-method",
            "ev-method",
            "chunk-method",
            "Method and architecture evidence.",
            "https://papers.example/focal",
        ),
        (
            "obs-results",
            "ev-results",
            "chunk-results",
            "Evaluation and results evidence.",
            "https://code.example/reproduction",
        ),
        (
            "obs-limitations",
            "ev-limitations",
            "chunk-limitations",
            "Limitations evidence.",
            "https://code.example/reproduction",
        ),
    ]
    if not include_method:
        rows = [row for row in rows if row[2] != "chunk-method"]
    if not include_results:
        rows = [row for row in rows if row[2] != "chunk-results"]
    if not include_limitations:
        rows = [row for row in rows if row[2] != "chunk-limitations"]
    if source_count == 1:
        rows = [(*row[:4], "https://papers.example/focal") for row in rows]
    for observation_id, evidence_id, chunk_id, text, source_ref in rows:
        board.append_observation(
            Observation(
                "dossier-paper",
                observation_id,
                (evidence_id,),
                chunk_id,
                text,
                source_ref,
            )
        )
    return board


def policy(**updates: Any) -> PaperAtlasPolicy:
    values: dict[str, Any] = {
        "max_wall_seconds": 120.0,
        "max_model_cost_usd": 2.0,
        "max_cost_per_call_usd": 0.1,
        "max_research_rounds": 4,
        "max_child_workflows": 2,
        "min_independent_sources": 2,
        "context_max_chars": 20_000,
        "context_max_chunks": 20,
        "context_max_tokens": 8_000,
        "preferred_providers": ("fixture",),
    }
    values.update(updates)
    return PaperAtlasPolicy(**values)


def registry(*drivers: FakeDriver) -> ModelRegistry:
    return ModelRegistry(tuple(drivers), config_revision="fixture-registry-v1")


def operation_names() -> tuple[PaperAtlasOperationName, ...]:
    return (
        "paper_walkthrough",
        "nearest_neighbor_search",
        "ancestry_analysis",
        "competing_route_analysis",
        "missing_evidence_search",
        "novelty_analysis",
        "skeptical_critique",
        "targeted_research",
        "opportunity_analysis",
        "experiment_compilation",
        "synthesis",
    )


def limitations_negative_receipt() -> CriticalNegativeSearchReceipt:
    return CriticalNegativeSearchReceipt.create(
        role="limitations",
        query="focal paper limitations failure cases",
        source_refs=(
            "https://papers.example/focal",
            "https://code.example/reproduction",
        ),
        searched_at="2026-07-11T00:00:00Z",
    )
