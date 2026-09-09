from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, overload

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.orchestrator import ToolBroker
from getinfo.paper_atlas.build_coordinator import (
    PaperAtlasBuildCoordinator,
)
from getinfo.paper_atlas.build_receipt import PaperAtlasBuildReceipt
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.contracts import (
    FrontierInterrupt,
    PaperAtlasBuildInputs,
    PaperAtlasPolicy,
)
from getinfo.paper_atlas.construction_integrity import (
    _seal_production_construction,
    require_builder_construction_seal,
)
from getinfo.paper_atlas.dependencies import (
    PaperAtlasBuildRequest,
    PaperAtlasDependencyAuthority,
)
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.investigation_adapter import (
    InvestigationObservationResolver,
    InvestigationWorkflow,
)
from getinfo.paper_atlas.operation_registry import (
    DEFAULT_CONTRACTS_PATH,
    load_operation_instructions,
)
from getinfo.paper_atlas.source_corroboration import (
    SourceCorroborationEvaluator,
)
from getinfo.paper_atlas.production_capabilities import (
    _coordinator_construction_capability,
)


class PaperAtlasBuildInputPort(Protocol):
    """Legacy diagnostic type; caller-authored build inputs are incompatible."""

    def load(
        self,
        dossier_id: str,
        focal_paper_id: str,
    ) -> PaperAtlasBuildInputs: ...


class PaperAtlasInvestigationPort(Protocol):
    """Legacy diagnostic type; use the governed InvestigationWorkflow."""

    def execute(self, **values: object) -> object: ...


class PaperAtlasBuildRequestFactory(Protocol):
    def create(
        self,
        dossier_id: str,
        focal_paper_id: str,
    ) -> PaperAtlasBuildRequest: ...


class PaperAtlasProductionComposition:
    """Sealed, re-attested production authority graph for Task 4."""

    __slots__ = (
        "blackboard",
        "dependency_authority",
        "dossier_repository",
        "evidence_authority",
        "investigation_observation_resolver",
        "investigation_workflow",
        "repository",
        "corroboration_evaluator",
        "_sealed",
    )

    def __init__(self, **_: object) -> None:
        raise TypeError("use PaperAtlasProductionComposition.create")

    @classmethod
    def create(
        cls,
        *,
        blackboard: ResearchBlackboard,
        repository: object,
        dependency_authority: object,
        evidence_authority: object,
        dossier_repository: object,
        corroboration_evaluator: object,
        investigation_workflow: object | None = None,
        investigation_observation_resolver: object | None = None,
    ) -> "PaperAtlasProductionComposition":
        value = object.__new__(cls)
        object.__setattr__(value, "_sealed", False)
        for name, item in (
            ("blackboard", blackboard),
            ("repository", repository),
            ("dependency_authority", dependency_authority),
            ("evidence_authority", evidence_authority),
            ("dossier_repository", dossier_repository),
            ("corroboration_evaluator", corroboration_evaluator),
            ("investigation_workflow", investigation_workflow),
            (
                "investigation_observation_resolver",
                investigation_observation_resolver,
            ),
        ):
            object.__setattr__(value, name, item)
        value.attest()
        object.__setattr__(value, "_sealed", True)
        return value

    def __setattr__(self, name: str, value: object) -> None:
        if getattr(self, "_sealed", False):
            raise AttributeError("production composition is sealed")
        object.__setattr__(self, name, value)

    def attest(self) -> None:
        """Reject substituted protocol implementations before every build."""

        from getinfo.dossiers.repository import SQLDossierRepository
        from getinfo.experiments.persistence import (
            ExperimentLifecycleRepository,
        )
        from getinfo.investigation.loop import InvestigationLoop
        from getinfo.paper_atlas.authority import (
            RepositoryPaperAuthority,
            require_repository_paper_authority,
        )
        from getinfo.paper_atlas.dependencies import (
            RepositoryPaperAtlasDependencyAuthority,
        )
        from getinfo.paper_atlas.investigation_adapter import (
            InvestigationLoopAdapter,
            RepositoryInvestigationObservationResolver,
        )
        from getinfo.paper_atlas.repository import PaperAtlasRepository

        if type(self.blackboard) is not ResearchBlackboard:
            raise TypeError("production composition requires ResearchBlackboard")
        if type(self.repository) is not PaperAtlasRepository:
            raise TypeError("production composition requires PaperAtlasRepository")
        authority = self.repository.validate_authority()
        if type(authority) is not RepositoryPaperAuthority:
            raise TypeError("production composition requires sealed repository authority")
        require_repository_paper_authority(authority)
        if (
            type(self.dependency_authority)
            is not RepositoryPaperAtlasDependencyAuthority
            or self.dependency_authority.repository is not self.repository
            or self.dependency_authority.authority is not authority
            or self.dependency_authority.blackboard is not self.blackboard
        ):
            raise TypeError("production composition requires repository dependency authority")
        experiment_repository = self.dependency_authority.experiment_repository
        if experiment_repository is not None and (
            type(experiment_repository) is not ExperimentLifecycleRepository
            or experiment_repository.connection is not self.repository.connection
        ):
            raise TypeError(
                "production composition requires the repository-bound "
                "experiment lifecycle"
            )
        if self.evidence_authority is not authority:
            raise TypeError("production composition requires repository evidence authority")
        if (
            type(self.dossier_repository) is not SQLDossierRepository
            or self.dossier_repository.connection is not self.repository.connection
            or self.dossier_repository.dialect != self.repository.dialect
        ):
            raise TypeError("production composition requires SQL source identity repository")
        if (
            type(self.corroboration_evaluator)
            is not SourceCorroborationEvaluator
            or self.corroboration_evaluator.evidence_authority is not authority
            or self.corroboration_evaluator.dossier_repository
            is not self.dossier_repository
        ):
            raise TypeError("production composition requires sealed corroboration evaluator")
        if (self.investigation_workflow is None) != (
            self.investigation_observation_resolver is None
        ):
            raise TypeError("production composition requires paired investigation authorities")
        if self.investigation_workflow is not None and (
            type(self.investigation_workflow) is not InvestigationLoopAdapter
            or type(self.investigation_observation_resolver)
            is not RepositoryInvestigationObservationResolver
            or self.investigation_workflow.blackboard is not self.blackboard
            or self.investigation_workflow.evidence_authority is not authority
            or type(self.investigation_workflow.loop) is not InvestigationLoop
            or self.investigation_observation_resolver.evidence_authority
            is not authority
            or self.investigation_observation_resolver.dossier_repository
            is not self.dossier_repository
        ):
            raise TypeError("production composition requires governed investigation authorities")


class PaperAtlasBuilder:
    """Compose the repository-authoritative Task 4 workflow."""

    __slots__ = (
        "_composition",
        "request_factory",
        "coordinator",
        "_sealed",
        "__weakref__",
    )

    def __setattr__(self, name: str, value: object) -> None:
        if getattr(self, "_sealed", False):
            raise AttributeError("Paper Atlas production builder is sealed")
        object.__setattr__(self, name, value)

    def __init__(
        self,
        *,
        state_dir: str | Path,
        gateway_state_dir: str | Path,
        composition: PaperAtlasProductionComposition,
        model_registry: ModelRegistry,
        tool_broker: ToolBroker,
        integrity_key: bytes,
        request_factory: PaperAtlasBuildRequestFactory | None = None,
        contracts_path: str | Path = DEFAULT_CONTRACTS_PATH,
        clock: Callable[[], float] | None = None,
        utcnow: Callable[[], datetime] | None = None,
        gateway_crash_hook: Callable[[str, str], None] | None = None,
        outbox_crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        object.__setattr__(self, "_sealed", False)
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError(
                "paper atlas integrity key must be at least 32 bytes"
            )
        if type(composition) is not PaperAtlasProductionComposition:
            raise TypeError("PaperAtlasBuilder requires a production composition")
        composition.attest()
        self._composition = composition
        self.request_factory = request_factory
        store = PaperAtlasBuildStore(state_dir, integrity_key=integrity_key)
        now = utcnow or (lambda: datetime.now(timezone.utc))
        self.coordinator = PaperAtlasBuildCoordinator(
            construction_capability=_coordinator_construction_capability(),
            gateway_state_dir=gateway_state_dir,
            model_registry=model_registry,
            tool_broker=tool_broker,
            authority_context=composition,
            store=store,
            integrity_key=integrity_key,
            instructions=load_operation_instructions(contracts_path),
            clock=clock or time.monotonic,
            utcnow=now,
            gateway_crash_hook=gateway_crash_hook,
            outbox_crash_hook=outbox_crash_hook,
        )
        _seal_production_construction(
            builder=self,
            composition=composition,
            coordinator=self.coordinator,
            integrity_key=integrity_key,
        )
        object.__setattr__(self, "_sealed", True)

    @overload
    def build(
        self,
        request: PaperAtlasBuildRequest,
        policy: PaperAtlasPolicy,
        *,
        frontier_interrupt: FrontierInterrupt | None = None,
    ) -> PaperAtlasBuildReceipt: ...

    @overload
    def build(
        self,
        request: str,
        policy: str,
        legacy_policy: PaperAtlasPolicy,
        *,
        frontier_interrupt: FrontierInterrupt | None = None,
    ) -> PaperAtlasBuildReceipt: ...

    def build(
        self,
        request: PaperAtlasBuildRequest | str,
        policy: PaperAtlasPolicy | str,
        legacy_policy: PaperAtlasPolicy | None = None,
        *,
        frontier_interrupt: FrontierInterrupt | None = None,
    ) -> PaperAtlasBuildReceipt:
        require_builder_construction_seal(
            builder=self,
            composition=self._composition,
            coordinator=self.coordinator,
        )
        if self._composition is not None:
            self._composition.attest()
        if isinstance(request, PaperAtlasBuildRequest):
            if not isinstance(policy, PaperAtlasPolicy):
                raise TypeError("Paper Atlas build requires a typed policy")
            if legacy_policy is not None:
                raise TypeError("unexpected legacy policy argument")
            resolved_request = request
            resolved_policy = policy
        else:
            if (
                not isinstance(policy, str)
                or not isinstance(legacy_policy, PaperAtlasPolicy)
                or self.request_factory is None
            ):
                raise TypeError(
                    "legacy positional builds require a trusted "
                    "PaperAtlasBuildRequestFactory"
                )
            resolved_request = self.request_factory.create(request, policy)
            resolved_policy = legacy_policy
        return self.coordinator.build(
            resolved_request,
            resolved_policy,
            frontier_interrupt=frontier_interrupt,
        )


__all__ = [
    "PaperAtlasBuildInputPort",
    "PaperAtlasBuildRequestFactory",
    "PaperAtlasBuilder",
    "PaperAtlasInvestigationPort",
    "PaperAtlasProductionComposition",
]
