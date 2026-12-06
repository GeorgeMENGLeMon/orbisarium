from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


AGENT_SYSTEMS_BRANCH_IDS = (
    "reasoning_and_planning",
    "tool_use_and_environment_interaction",
    "memory_reflection_and_context",
    "multi_agent_coordination",
    "computer_use_and_gui_agents",
    "embodied_and_world_agents",
    "evaluation_reliability_and_safety",
    "learning_and_self_improvement",
)

REQUIRED_EVIDENCE_ROLES = (
    "primary_method",
    "implementation_artifact",
    "benchmark_or_evaluation",
    "contrasting_or_negative",
)


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())


@dataclass(frozen=True)
class AgentSystemsBranch:
    id: str
    title: str
    scope: str
    research_questions: tuple[str, ...]
    required_evidence_roles: tuple[str, ...]
    source_type_targets: tuple[str, ...]
    canonical_methods: tuple[str, ...]
    benchmark_families: tuple[str, ...]
    falsification_targets: tuple[str, ...]
    seed_sources: tuple[dict[str, Any], ...]
    minimum_documents: int
    minimum_chunks: int


@dataclass(frozen=True)
class AgentSystemsOntology:
    schema_version: int
    domain_id: str
    title: str
    branches: tuple[AgentSystemsBranch, ...]

    @property
    def branch_ids(self) -> tuple[str, ...]:
        return tuple(branch.id for branch in self.branches)


def load_agent_systems_ontology(path: str | Path) -> AgentSystemsOntology:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    domain = payload.get("domain") if isinstance(payload.get("domain"), dict) else {}
    raw_branches = payload.get("branches") if isinstance(payload.get("branches"), list) else []
    branches: list[AgentSystemsBranch] = []
    for raw in raw_branches:
        if not isinstance(raw, dict):
            raise ValueError("agent systems ontology contains a non-object branch")
        branches.append(
            AgentSystemsBranch(
                id=str(raw.get("id") or "").strip(),
                title=str(raw.get("title") or "").strip(),
                scope=str(raw.get("scope") or "").strip(),
                research_questions=_strings(raw.get("research_questions")),
                required_evidence_roles=_strings(raw.get("required_evidence_roles")),
                source_type_targets=_strings(raw.get("source_type_targets")),
                canonical_methods=_strings(raw.get("canonical_methods")),
                benchmark_families=_strings(raw.get("benchmark_families")),
                falsification_targets=_strings(raw.get("falsification_targets")),
                seed_sources=tuple(
                    dict(item)
                    for item in (raw.get("seed_sources") or [])
                    if isinstance(item, dict)
                ),
                minimum_documents=int(raw.get("minimum_documents") or 0),
                minimum_chunks=int(raw.get("minimum_chunks") or 0),
            )
        )

    branch_ids = tuple(branch.id for branch in branches)
    if branch_ids != AGENT_SYSTEMS_BRANCH_IDS:
        raise ValueError(
            "agent systems ontology branch set mismatch: "
            f"expected={AGENT_SYSTEMS_BRANCH_IDS!r} actual={branch_ids!r}"
        )
    if len(set(branch_ids)) != len(branch_ids):
        raise ValueError("agent systems ontology contains duplicate branch ids")
    if str(domain.get("id") or "") != "agent_systems":
        raise ValueError("agent systems ontology domain id must be agent_systems")
    for branch in branches:
        if not branch.title or not branch.scope:
            raise ValueError(f"agent systems branch lacks title or scope: {branch.id}")
        if len(branch.research_questions) < 2:
            raise ValueError(f"agent systems branch lacks research questions: {branch.id}")
        if set(branch.required_evidence_roles) != set(REQUIRED_EVIDENCE_ROLES):
            raise ValueError(f"agent systems branch evidence roles are incomplete: {branch.id}")
        if branch.minimum_documents < 1 or branch.minimum_chunks < 1:
            raise ValueError(f"agent systems branch coverage minimum is invalid: {branch.id}")
        if not branch.falsification_targets:
            raise ValueError(f"agent systems branch lacks falsification targets: {branch.id}")
        if not branch.seed_sources:
            raise ValueError(f"agent systems branch lacks seed sources: {branch.id}")
        if any(not source.get("url") or not source.get("type") for source in branch.seed_sources):
            raise ValueError(f"agent systems branch has invalid seed source: {branch.id}")

    return AgentSystemsOntology(
        schema_version=int(payload.get("schemaVersion") or 0),
        domain_id="agent_systems",
        title=str(domain.get("title") or "Agent Systems"),
        branches=tuple(branches),
    )
