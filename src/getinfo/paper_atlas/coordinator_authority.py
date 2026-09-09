from __future__ import annotations

from typing import Protocol

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.paper_atlas.dependencies import PaperAtlasDependencyAuthority
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.investigation_adapter import (
    InvestigationObservationResolver,
    InvestigationWorkflow,
)
from getinfo.paper_atlas.source_corroboration import (
    SourceCorroborationEvaluator,
)


class PaperAtlasCoordinatorAuthorityContext(Protocol):
    """One immutable authority graph for a coordinator lifetime."""

    blackboard: ResearchBlackboard
    dependency_authority: PaperAtlasDependencyAuthority
    repository: object
    evidence_authority: EvidenceAuthorityPort
    corroboration_evaluator: SourceCorroborationEvaluator
    investigation_workflow: InvestigationWorkflow | None
    investigation_observation_resolver: (
        InvestigationObservationResolver | None
    )

    def attest(self) -> None: ...


class SealedPaperAtlasCoordinatorAuthority:
    """Expose authority dependencies without allowing post-init replacement."""

    _SEALED_AUTHORITY_NAMES = frozenset(
        {
            "_authority_context",
            "_authority_sealed",
            "blackboard",
            "dependency_authority",
            "repository",
            "evidence_authority",
            "corroboration_evaluator",
            "investigation_workflow",
            "investigation_observation_resolver",
        }
    )
    _authority_context: PaperAtlasCoordinatorAuthorityContext
    _authority_sealed: bool

    def _initialize_authority_context(
        self,
        authority_context: PaperAtlasCoordinatorAuthorityContext,
    ) -> None:
        object.__setattr__(self, "_authority_sealed", False)
        authority_context.attest()
        object.__setattr__(self, "_authority_context", authority_context)
        object.__setattr__(self, "_authority_sealed", True)

    def __setattr__(self, name: str, value: object) -> None:
        if (
            getattr(self, "_authority_sealed", False)
            and name in self._SEALED_AUTHORITY_NAMES
        ):
            raise AttributeError(
                "Paper Atlas coordinator authority context is sealed"
            )
        object.__setattr__(self, name, value)

    @property
    def blackboard(self) -> ResearchBlackboard:
        return self._authority_context.blackboard

    @property
    def dependency_authority(self) -> PaperAtlasDependencyAuthority:
        return self._authority_context.dependency_authority

    @property
    def repository(self) -> object:
        return self._authority_context.repository

    @property
    def evidence_authority(self) -> EvidenceAuthorityPort:
        return self._authority_context.evidence_authority

    @property
    def corroboration_evaluator(self) -> SourceCorroborationEvaluator:
        return self._authority_context.corroboration_evaluator

    @property
    def investigation_workflow(self) -> InvestigationWorkflow | None:
        return self._authority_context.investigation_workflow

    @property
    def investigation_observation_resolver(
        self,
    ) -> InvestigationObservationResolver | None:
        return self._authority_context.investigation_observation_resolver


__all__ = [
    "PaperAtlasCoordinatorAuthorityContext",
    "SealedPaperAtlasCoordinatorAuthority",
]
