from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from getinfo.experiments.models import (
    ArtifactRef,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    ExperimentBlueprint,
    MetricSpec,
    VariantManifest,
)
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
    PaperAtlasOperationName,
    PaperAtlasPolicy,
    artifact_sha256,
    digest,
)
from getinfo.paper_atlas.build_coordinator import (
    _PaperAtlasBuildCoordinatorCore,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.construction_integrity import (
    _seal_production_construction,
)
from getinfo.paper_atlas.dependencies import (
    AuthoritativeDependencySnapshot,
    AuthoritativeObjectRef,
    PaperAtlasAnalysisOutputKind,
    PaperAtlasAnalysisOutputRef,
    PaperAtlasBuildRequest,
    PaperAtlasSeedRef,
    ResolvedAnalysisOutput,
    ResolvedCriticalEvidence,
)
from getinfo.paper_atlas.integrity import EvidenceReceipt
from getinfo.paper_atlas.lineage import LineageResult
from getinfo.paper_atlas.method_anatomy import MethodAnatomy, NoveltyDelta
from getinfo.paper_atlas.operation_models import (
    AncestryAnalysis,
    CompetingRoute,
    CompetingRouteAnalysis,
    EvidenceBoundClaim,
    EvidenceBoundContradiction,
    ExperimentCompilation,
    GraphObjectReference,
    MissingEvidenceAudit,
    NearestNeighborAnalysis,
    NeighborAssessment,
    NoveltyAnalysis,
    OpportunityAnalysis,
    OpportunityBlueprintBinding,
    PaperAtlasSynthesis,
    PaperWalkthrough,
    SkepticalCritique,
    TargetedResearchRound,
    operation_envelope_model,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityCandidate,
    OpportunityMiningResult,
)
from getinfo.paper_atlas.relations import RelationMiningResult
from getinfo.paper_atlas.resolver import PaperIdentityResolution
from getinfo.paper_atlas.semantic_validation import claim_sha256
from getinfo.paper_atlas.source_corroboration import (
    SourceCorroborationEvaluator,
)
from getinfo.paper_atlas.operation_registry import (
    DEFAULT_CONTRACTS_PATH,
    load_operation_instructions,
)

from ._builder_support import current_seed_atlas


KEY = b"paper-atlas-task-four-corrective-key!"
EVIDENCE_IDS = ("ev-a", "ev-b")
FIXED_NOW = datetime(2026, 7, 27, tzinfo=timezone.utc)


def utcnow() -> datetime:
    return FIXED_NOW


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


class TestEvidenceAuthority:
    __test__ = False
    repository_backed = True
    issuer_id = "task4-test-authority"

    def __init__(self) -> None:
        self.receipts = {
            evidence_id: EvidenceReceipt(
                id=evidence_id,
                receipt_type="source",
                issuer_id=self.issuer_id,
                issued_at="2026-07-27T00:00:00Z",
                dossier_id="dossier-paper",
                privacy_scope="public",
                kind="document_chunk",
                authorized=True,
                authorization_scope="paper_atlas",
                purpose="task4_test",
                subject_id="paper-focus",
                object_id="paper-focus",
                predicate="supports",
                source_span=f"Source evidence {evidence_id}",
                source_document_id=f"document-{evidence_id}",
                document_chunk_id=f"chunk-{evidence_id}",
                source_content_sha256=digest(f"source:{evidence_id}"),
                receipt_sha256=digest(f"receipt:{evidence_id}"),
                canonical_source_id=f"source-family-{evidence_id}",
                canonical_work_id=f"work-{evidence_id}",
            )
            for evidence_id in EVIDENCE_IDS
        }

    def get_receipt(self, evidence_id: str) -> EvidenceReceipt | None:
        return self.receipts.get(evidence_id)


class TestSourceRepository:
    __test__ = False

    def canonical_source_identity_for_document(
        self, document_id: str
    ) -> object | None:
        evidence_id = document_id.removeprefix("document-")
        if evidence_id not in EVIDENCE_IDS:
            return None
        return SimpleNamespace(
            source_id=f"source-family-{evidence_id}",
            canonical_work_id=f"work-{evidence_id}",
            independence_group=f"group-{evidence_id}",
            provenance_kind="original_paper",
            identity_sha256=digest(f"identity:{evidence_id}"),
            counts_as_independent=True,
        )


def blackboard(path: Path) -> ResearchBlackboard:
    board = ResearchBlackboard(path)
    for evidence_id in EVIDENCE_IDS:
        board.ensure_observation(
            Observation(
                dossier_id="dossier-paper",
                observation_id=f"observation-{evidence_id}",
                evidence_ids=(evidence_id,),
                chunk_id=f"chunk-{evidence_id}",
                text=f"Independent source evidence {evidence_id}.",
                source_ref=f"https://{evidence_id}.example.test/paper",
                observation_type="document_chunk",
            )
        )
    return board


def policy(**changes: object) -> PaperAtlasPolicy:
    values = PaperAtlasPolicy.fixture().model_dump()
    values.update(changes)
    return PaperAtlasPolicy.model_validate(values)


def request() -> PaperAtlasBuildRequest:
    seed = current_seed_atlas()
    return PaperAtlasBuildRequest(
        dossier_id="dossier-paper",
        focal_paper_id="paper-focus",
        seed=PaperAtlasSeedRef(atlas_id=seed.id),
        analysis_outputs=tuple(
            PaperAtlasAnalysisOutputRef(
                kind=kind,
                output_id=f"output-{kind.value}",
            )
            for kind in PaperAtlasAnalysisOutputKind
        ),
        critical_evidence=tuple(
            {
                "role": role,
                "evidence_id": EVIDENCE_IDS[index % 2],
            }
            for index, role in enumerate(
                (
                    "abstract_problem",
                    "method_architecture",
                    "evaluation_results",
                    "limitations",
                )
            )
        ),
    )


@dataclass(frozen=True)
class _TestCoordinatorAuthorityContext:
    blackboard: ResearchBlackboard
    dependency_authority: object
    repository: object
    evidence_authority: object
    corroboration_evaluator: SourceCorroborationEvaluator
    investigation_workflow: object | None = None
    investigation_observation_resolver: object | None = None

    def attest(self) -> None:
        return None


class _TestPaperAtlasBuilder:
    """Test-only coordinator wrapper; never crosses the production boundary."""

    def __init__(
        self,
        *,
        coordinator: _PaperAtlasBuildCoordinatorCore,
        request_factory: object | None,
    ) -> None:
        self.coordinator = coordinator
        self.request_factory = request_factory

    def build(
        self,
        request_value: PaperAtlasBuildRequest | str,
        policy_value: PaperAtlasPolicy | str,
        legacy_policy: PaperAtlasPolicy | None = None,
        *,
        frontier_interrupt: object | None = None,
    ) -> object:
        if isinstance(request_value, PaperAtlasBuildRequest):
            if not isinstance(policy_value, PaperAtlasPolicy):
                raise TypeError("Paper Atlas build requires a typed policy")
            resolved_request = request_value
            resolved_policy = policy_value
        else:
            if (
                not isinstance(policy_value, str)
                or not isinstance(legacy_policy, PaperAtlasPolicy)
                or self.request_factory is None
            ):
                raise TypeError(
                    "legacy positional builds require a trusted "
                    "PaperAtlasBuildRequestFactory"
                )
            resolved_request = self.request_factory.create(
                request_value,
                policy_value,
            )
            resolved_policy = legacy_policy
        return self.coordinator.build(
            resolved_request,
            resolved_policy,
            frontier_interrupt=frontier_interrupt,
        )


def _test_builder(
    *,
    state_dir: Path,
    gateway_state_dir: Path,
    board: ResearchBlackboard,
    model_registry: ModelRegistry,
    tool_broker: object,
    dependency_authority: object,
    repository: object,
    evidence_authority: object,
    corroboration_evaluator: SourceCorroborationEvaluator,
    integrity_key: bytes,
    request_factory: object | None = None,
    clock: object | None = None,
    utcnow: object | None = None,
    gateway_crash_hook: object | None = None,
) -> object:
    """Only test modules may cross the builder's fake-authority boundary."""

    if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
        raise ValueError("paper atlas integrity key must be at least 32 bytes")
    context = _TestCoordinatorAuthorityContext(
        blackboard=board,
        dependency_authority=dependency_authority,
        repository=repository,
        evidence_authority=evidence_authority,
        corroboration_evaluator=corroboration_evaluator,
    )
    coordinator = _PaperAtlasBuildCoordinatorCore(
        gateway_state_dir=gateway_state_dir,
        model_registry=model_registry,
        tool_broker=tool_broker,
        authority_context=context,
        store=PaperAtlasBuildStore(state_dir, integrity_key=integrity_key),
        integrity_key=integrity_key,
        instructions=load_operation_instructions(DEFAULT_CONTRACTS_PATH),
        clock=clock or FakeClock(),
        utcnow=utcnow or globals()["utcnow"],
        gateway_crash_hook=gateway_crash_hook,
    )
    builder = _TestPaperAtlasBuilder(
        coordinator=coordinator,
        request_factory=request_factory,
    )
    _seal_production_construction(
        builder=builder,
        composition=context,
        coordinator=coordinator,
        integrity_key=integrity_key,
    )
    return builder


def _blueprint() -> ExperimentBlueprint:
    dataset_artifact = ArtifactRef(
        digest("dataset"),
        "fixtures/dataset.json",
        "run-fixture",
        "application/json",
        10,
    )
    dataset = DatasetManifest(
        "dataset-manifest",
        "Fixture dataset",
        (DatasetInput("dataset.json", dataset_artifact),),
        "fixture-license",
        "public",
        "train=test",
        "curated",
        "retained test fixture",
        "curated",
        ("workload-a",),
    )
    environment = EnvironmentManifest(
        "environment-manifest",
        "a" * 40,
        ArtifactRef(
            digest("dependency-lock"),
            "fixtures/requirements.lock",
            "run-fixture",
            "text/plain",
            10,
        ),
        "python-3.12",
        "portable-test",
        (("PYTHONHASHSEED", "0"),),
    )
    baseline_artifact = ArtifactRef(
        digest("baseline"),
        "fixtures/baseline.py",
        "run-fixture",
        "text/x-python",
        10,
    )
    candidate_artifact = ArtifactRef(
        digest("candidate"),
        "fixtures/candidate.py",
        "run-fixture",
        "text/x-python",
        10,
    )
    baseline = VariantManifest(
        "baseline",
        baseline_artifact,
        ("python", "baseline.py"),
        dataset.manifest_sha256,
        environment.manifest_sha256,
    )
    candidate = VariantManifest(
        "candidate",
        candidate_artifact,
        ("python", "candidate.py"),
        dataset.manifest_sha256,
        environment.manifest_sha256,
    )
    metric = MetricSpec(
        "accuracy",
        "higher_is_better",
        "ratio",
        "mean",
        0.5,
        0.01,
        10,
        "normal_95",
        0.95,
        0.01,
        "promotion",
    )
    budget = ComputeBudget(2, 0, 2048, 1024, 60, 2, False, 1.0)
    return ExperimentBlueprint(
        "blueprint-a",
        "dossier-paper",
        "opportunity-a",
        "The candidate improves accuracy.",
        "snapshot-a",
        digest("snapshot-a"),
        "smoke_test",
        dataset,
        baseline,
        candidate,
        environment,
        (metric,),
        budget,
        "Reject if accuracy does not improve.",
        ("python", "validate.py"),
        "standard",
        EVIDENCE_IDS,
        ("independent-review",),
    )


def _opportunity() -> OpportunityCandidate:
    values = {
        "opportunity_id": "opportunity-a",
        "source_kind": "missing_ablation",
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "status": "accepted",
        "research_problem_reframe": "Test the bounded method.",
        "falsifiable_hypothesis": (
            "The candidate improves held-out accuracy by at least 5 points."
        ),
        "mechanistic_rationale": "The candidate removes one bottleneck.",
        "minimum_experiment": {
            "steps": (
                "freeze the held-out dataset",
                "run baseline and candidate over five seeds",
                "compare paired held-out accuracy",
            ),
            "controls": ("same model", "same decoding budget"),
            "seeds": (1, 2, 3, 4, 5),
            "evaluation_protocol": "paired bootstrap confidence interval",
            "decision_threshold": "at least 5 percentage points",
        },
        "gap": "Independent evaluation is missing.",
        "baseline": "baseline",
        "candidate": "candidate",
        "metric": "held-out accuracy",
        "metric_id": "accuracy",
        "mechanism_id": "mechanism-a",
        "expected_observation": "accuracy improves",
        "disconfirming_observation": "accuracy does not improve",
        "data": "fixture dataset",
        "code": "fixture code",
        "compute_estimate": "one minute",
        "evidence_ids": EVIDENCE_IDS,
        "uncertainty": 0.2,
        "expires_at": datetime(2027, 7, 27, tzinfo=timezone.utc),
        "failure_modes": ("dataset shift",),
        "stop_rule": "Stop after the bounded run.",
        "discovery_method": "repository_opportunity_analysis",
        "blockers": (),
        "authority_receipt_id": "opportunity-receipt",
        "authority_issuer_id": "task4-test-authority",
        "authority_receipt_sha256": digest("opportunity-receipt"),
        "authority_signature_sha256": digest("opportunity-signature"),
    }
    return OpportunityCandidate.model_construct(
        **values,
        opportunity_sha256=digest(values),
    )


def dependency_snapshot() -> AuthoritativeDependencySnapshot:
    opportunity = _opportunity()
    blueprint = _blueprint()
    empty_payloads = {
        PaperAtlasAnalysisOutputKind.IDENTITY_RESOLUTION: (
            PaperIdentityResolution.model_construct(
                canonical_papers=(),
                alias_candidates=(),
                unresolved_records=(),
                final_state_sha256=digest("identity-state"),
                operation_audit_sha256=digest("identity-audit"),
                result_sha256=digest("identity-result"),
            )
        ),
        PaperAtlasAnalysisOutputKind.LINEAGE: LineageResult.model_construct(
            focal_paper_id="paper-focus",
            dossier_id="dossier-paper",
            privacy_scope="public",
            ancestor_ids=(),
            descendant_ids=(),
            factual_edges=(),
            candidate_edges=(),
            conflicts=(),
            paths=(),
            result_sha256=digest("lineage-result"),
        ),
        PaperAtlasAnalysisOutputKind.RELATIONS: (
            RelationMiningResult.model_construct(
                focal_id="paper-focus",
                dossier_id="dossier-paper",
                privacy_scope="public",
                relations=(),
                candidates=(),
                result_sha256=digest("relations-result"),
            )
        ),
        PaperAtlasAnalysisOutputKind.METHOD_ANATOMY: (
            MethodAnatomy.model_construct(
                paper_id="paper-focus",
                dossier_id="dossier-paper",
                privacy_scope="public",
                components=(),
                missing_components=(),
                evidence_ids=(),
                blockers=(),
                anatomy_sha256=digest("method-result"),
            )
        ),
        PaperAtlasAnalysisOutputKind.NOVELTY: NoveltyDelta.model_construct(
            focal_paper_id="paper-focus",
            comparison_paper_ids=(),
            dossier_id="dossier-paper",
            privacy_scope="public",
            deltas=(),
            blockers=(),
            result_sha256=digest("novelty-result"),
        ),
        PaperAtlasAnalysisOutputKind.OPPORTUNITIES: (
            OpportunityMiningResult.model_construct(
                accepted=(opportunity,),
                rejected=(),
                result_sha256=digest("opportunity-result"),
            )
        ),
    }
    outputs = []
    for kind in PaperAtlasAnalysisOutputKind:
        payload = empty_payloads[kind]
        refs = (
            (
                AuthoritativeObjectRef(
                    kind="opportunity",
                    object_id=opportunity.opportunity_id,
                    content_sha256=opportunity.opportunity_sha256,
                    authority_receipt_id=opportunity.authority_receipt_id,
                    authority_receipt_sha256=(
                        opportunity.authority_receipt_sha256
                    ),
                    evidence_ids=EVIDENCE_IDS,
                ),
            )
            if kind == PaperAtlasAnalysisOutputKind.OPPORTUNITIES
            else ()
        )
        outputs.append(
            ResolvedAnalysisOutput(
                output_id=f"output-{kind.value}",
                kind=kind,
                status="completed_validated",
                source_atlas_version_id="seed-version-a",
                payload_sha256=digest(payload),
                payload=payload,
                object_refs=refs,
                producer_receipt_id=f"producer-receipt-{kind.value}",
                producer_receipt_sha256=digest(
                    f"producer-receipt:{kind.value}"
                ),
                producer_execution_record_id=(
                    f"producer-execution-{kind.value}"
                ),
                producer_execution_record_sha256=digest(
                    f"producer-execution:{kind.value}"
                ),
                canonical_source_root_sha256=digest(
                    f"canonical-source-root:{kind.value}"
                ),
            )
        )
    seed = current_seed_atlas()
    critical = tuple(
        ResolvedCriticalEvidence(
            role=role,
            evidence_ids=(EVIDENCE_IDS[index % 2],),
            chunk_ids=(f"chunk-{EVIDENCE_IDS[index % 2]}",),
            authority_receipt_sha256s=(
                digest(f"receipt:{EVIDENCE_IDS[index % 2]}"),
            ),
        )
        for index, role in enumerate(
            (
                "abstract_problem",
                "method_architecture",
                "evaluation_results",
                "limitations",
            )
        )
    )
    payload = {
        "seed_version_id": "seed-version-a",
        "seed_version": 1,
        "seed_content_sha256": artifact_sha256(seed),
        "seed_artifact": seed,
        "identity_receipt_sha256": digest("identity-authority"),
        "outputs": tuple(outputs),
        "experiment_blueprints": (blueprint,),
        "critical_evidence": critical,
        "repository_attestation_sha256": digest("repository-attestation"),
    }
    return AuthoritativeDependencySnapshot(
        **payload,
        dependency_sha256=digest(payload),
    )


class FakeDependencyAuthority:
    def __init__(
        self,
        snapshot: AuthoritativeDependencySnapshot | None = None,
    ) -> None:
        self.snapshot = snapshot or dependency_snapshot()
        self.calls = 0

    def resolve(
        self,
        build_request: PaperAtlasBuildRequest,
        *,
        blackboard_sequence: int,
    ) -> AuthoritativeDependencySnapshot:
        self.calls += 1
        assert blackboard_sequence >= 2
        assert build_request.dossier_id == "dossier-paper"
        return self.snapshot


def _claim() -> EvidenceBoundClaim:
    return EvidenceBoundClaim(
        proposition="The evidence supports the bounded method.",
        claim_type="fact",
        confidence=0.9,
        evidence_ids=EVIDENCE_IDS,
        completion_relevance="critical",
        subject_refs=("paper-focus",),
    )


def _ref(
    object_id: str,
    *,
    kind: str = "node",
    reference_type: str = "hypothesis",
    object_sha256: str | None = None,
) -> GraphObjectReference:
    return GraphObjectReference(
        reference_type=reference_type,
        object_kind=kind,
        object_id=object_id,
        object_sha256=object_sha256 or digest(object_id),
        evidence_ids=EVIDENCE_IDS,
    )


def operation_envelope(
    operation: PaperAtlasOperationName,
    *,
    authority: TestEvidenceAuthority,
    malformed: bool = False,
    critical_contradiction: bool = False,
    opportunity: OpportunityCandidate | None = None,
    blueprint: ExperimentBlueprint | None = None,
) -> dict[str, object]:
    if malformed:
        return {"operation_id": operation}
    claim = _claim()
    claim_hash = claim_sha256(
        claim,
        authority=authority,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )
    opportunity = opportunity or _opportunity()
    blueprint = blueprint or _blueprint()
    payloads = {
        "paper_walkthrough": PaperWalkthrough(
            problem=claim,
            method_component_refs=(_ref("method-a"),),
            evaluation_claims=(claim,),
            limitation_claims=(claim,),
        ),
        "nearest_neighbor_search": NearestNeighborAnalysis(
            neighbors=(
                NeighborAssessment(
                    canonical_paper_id="paper-neighbor",
                    basis="method",
                    disposition="neighbor",
                    rationale="It tests the same method.",
                    evidence_ids=EVIDENCE_IDS,
                ),
            )
        ),
        "ancestry_analysis": AncestryAnalysis(
            candidate_edge_refs=(_ref("lineage-a", kind="edge"),)
        ),
        "competing_route_analysis": CompetingRouteAnalysis(
            routes=(
                CompetingRoute(
                    route_ref=_ref("route-a", kind="edge"),
                    label="Route A",
                    rationale="First bounded route.",
                    evidence_ids=EVIDENCE_IDS,
                ),
                CompetingRoute(
                    route_ref=_ref("route-b", kind="edge"),
                    label="Route B",
                    rationale="Second bounded route.",
                    evidence_ids=EVIDENCE_IDS,
                ),
            ),
            comparison_dimensions=("accuracy",),
        ),
        "missing_evidence_search": MissingEvidenceAudit(
            audited_claim_sha256s=(claim_hash,),
        ),
        "novelty_analysis": NoveltyAnalysis(
            unproven_questions=(claim,)
        ),
        "skeptical_critique": SkepticalCritique(
            gate_decision="accept",
            alternative_explanations=(claim,),
        ),
        "targeted_research": TargetedResearchRound(
            unchanged_object_refs=(_ref("method-a"),),
            experiment_impact="unchanged",
        ),
        "opportunity_analysis": OpportunityAnalysis(
            accepted_opportunity_refs=(
                _ref(
                    opportunity.opportunity_id,
                    kind="opportunity",
                    reference_type="authoritative",
                    object_sha256=opportunity.opportunity_sha256,
                ),
            )
        ),
        "experiment_compilation": ExperimentCompilation(
            opportunity_blueprint_bindings=(
                OpportunityBlueprintBinding(
                    opportunity_ref=_ref(
                        opportunity.opportunity_id,
                        kind="opportunity",
                        reference_type="authoritative",
                        object_sha256=opportunity.opportunity_sha256,
                    ),
                    blueprint_ref=_ref(
                        blueprint.blueprint_id,
                        kind="experiment",
                        reference_type="authoritative",
                        object_sha256=blueprint.blueprint_sha256,
                    ),
                    binding_evidence_ids=EVIDENCE_IDS,
                ),
            )
        ),
        "synthesis": PaperAtlasSynthesis(
            thesis="The evidence supports a bounded synthesis.",
            claim_sha256s=(claim_hash,),
            object_refs=(_ref("method-a"),),
            completion_recommendation="complete",
        ),
    }
    contradictions = (
        (
            EvidenceBoundContradiction(
                proposition="The two retained results conflict.",
                severity="critical",
                evidence_ids=EVIDENCE_IDS,
                resolution="open",
            ),
        )
        if critical_contradiction
        else ()
    )
    envelope = operation_envelope_model(operation)(
        operation_id=operation,
        status="completed",
        claims=(claim,),
        evidence_ids=EVIDENCE_IDS,
        uncertainty=(),
        gaps=(),
        contradictions=contradictions,
        graph_updates=(),
        child_workflow_requests=(),
        payload=payloads[operation],
    )
    return envelope.model_dump(mode="json")


class FakeDriver:
    def __init__(
        self,
        *,
        authority: TestEvidenceAuthority,
        provider: str = "fixture",
        model: str = "task4-fixture-model",
        health: str = "available",
        fail_calls: tuple[int, ...] = (),
        malformed_operation: str | None = None,
        response_model_override: str | None = None,
        critical_contradiction_operation: str | None = None,
        opportunity: OpportunityCandidate | None = None,
        blueprint: ExperimentBlueprint | None = None,
    ) -> None:
        self.authority = authority
        self.provider = provider
        self.model = model
        self.health = health
        self.fail_calls = set(fail_calls)
        self.malformed_operation = malformed_operation
        self.response_model_override = response_model_override
        self.critical_contradiction_operation = (
            critical_contradiction_operation
        )
        self.opportunity = opportunity
        self.blueprint = blueprint
        self.calls = 0
        self.requests: list[ModelRequest] = []
        self.last_response: ModelResponse | None = None
        self._lock = threading.Lock()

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
            self.health,
            "2026-07-27T00:00:00Z",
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
            call_no = self.calls
            self.requests.append(request)
        if call_no in self.fail_calls:
            response = ModelResponse(
                "failed",
                self.provider,
                self.model,
                error_type="provider_failure",
            )
            self.last_response = response
            return response
        payload = operation_envelope(
            operation,
            authority=self.authority,
            malformed=operation == self.malformed_operation,
            critical_contradiction=(
                operation == self.critical_contradiction_operation
            ),
            opportunity=self.opportunity,
            blueprint=self.blueprint,
        )
        response = ModelResponse(
            "completed",
            self.provider,
            self.response_model_override or self.model,
            output={
                "status": "completed",
                "summary": f"Completed {operation}.",
                "citations": ["ev-a"],
                "payload": payload,
            },
            usage=ProviderUsage(
                request_id=f"provider-{call_no}",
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


def registry(*drivers: FakeDriver) -> ModelRegistry:
    return ModelRegistry(drivers, config_revision="task4-test-r1")


@dataclass(frozen=True)
class FakeVersion:
    id: str
    content_sha256: str


class FakeRepository:
    def __init__(self) -> None:
        self.saved = []
        self._versions: dict[str, FakeVersion] = {}

    def save(self, artifact: object) -> FakeVersion:
        content_sha256 = artifact_sha256(artifact)
        existing = self._versions.get(content_sha256)
        if existing is not None:
            return existing
        self.saved.append(artifact)
        version = FakeVersion(
            id=f"{artifact.id}-version-{len(self.saved)}",
            content_sha256=content_sha256,
        )
        self._versions[content_sha256] = version
        return version


def corroboration(
    authority: TestEvidenceAuthority,
) -> SourceCorroborationEvaluator:
    return SourceCorroborationEvaluator(
        evidence_authority=authority,
        dossier_repository=TestSourceRepository(),
    )
