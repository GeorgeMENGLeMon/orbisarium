from __future__ import annotations

from getinfo.sources.models import (
    DiscoveredCandidate,
    DiscoveryBudget,
    EntityRef,
    EvidenceEdge,
    EvidenceGraph,
)


ALLOWED_DISCOVERY_EDGES = frozenset(
    {
        "coauthor",
        "citation",
        "affiliation",
        "maintainer",
        "invited_talk",
        "lab_member",
        "policy_author",
        "verified_mention",
        "portfolio_company",
        "advisor",
    }
)


def discover_candidates(
    seed: EntityRef,
    graph: EvidenceGraph,
    budget: DiscoveryBudget,
) -> list[DiscoveredCandidate]:
    if budget.max_depth < 1 or budget.max_candidates <= 0:
        return []
    candidates: list[DiscoveredCandidate] = []
    cost_used = 0
    seen: set[str] = {seed.id}
    adjacency: dict[str, list[EvidenceEdge]] = {}
    for edge in graph.edges:
        if (
            edge.edge_type in ALLOWED_DISCOVERY_EDGES
            and edge.evidence_ids
            and edge.confidence >= 0.55
        ):
            adjacency.setdefault(edge.source_id, []).append(edge)
    for edges in adjacency.values():
        edges.sort(key=lambda edge: (-edge.confidence, edge.cost, edge.target.id))

    queue: list[tuple[str, tuple[str, ...], int]] = [(seed.id, (seed.id,), 0)]
    while queue and len(candidates) < budget.max_candidates:
        current_id, path, depth = queue.pop(0)
        if depth >= budget.max_depth:
            continue
        for edge in adjacency.get(current_id, []):
            if edge.target.id in seen:
                continue
            if len(candidates) >= budget.max_candidates:
                break
            if cost_used + edge.cost > budget.max_total_cost:
                continue
            seen.add(edge.target.id)
            cost_used += edge.cost
            target_path = path + (edge.target.id,)
            target_depth = depth + 1
            candidates.append(
                DiscoveredCandidate(
                    entity=edge.target,
                    status="candidate",
                    discovery_path=target_path,
                    parent_entity_id=current_id,
                    edge_type=edge.edge_type,
                    evidence_ids=edge.evidence_ids,
                    source_url=edge.source_url,
                    expected_information_gain=min(
                        1.0,
                        edge.confidence / (1 + 0.15 * (target_depth - 1)),
                    ),
                    source_gap_served=f"expand_{edge.target.entity_type}_coverage",
                    cost=edge.cost,
                    trust_ceiling="probation",
                )
            )
            if target_depth < budget.max_depth:
                queue.append((edge.target.id, target_path, target_depth))
    return candidates
