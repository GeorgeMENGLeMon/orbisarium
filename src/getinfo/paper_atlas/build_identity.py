from __future__ import annotations

from dataclasses import dataclass

from getinfo.paper_atlas.build_state import (
    BlackboardFrontier,
    PaperAtlasBuildState,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot


@dataclass(frozen=True)
class BuildIdentitySelection:
    build_id: str
    predecessor_build_id: str | None
    existing_state: PaperAtlasBuildState | None


def _states(store: PaperAtlasBuildStore) -> tuple[PaperAtlasBuildState, ...]:
    states: list[PaperAtlasBuildState] = []
    for path in sorted((store.state_dir / "builds").glob("*")):
        if not (path / "events.jsonl").exists():
            continue
        try:
            states.append(store.load_state(path.name))
        except (FileNotFoundError, ValueError):
            continue
    return tuple(states)


def select_build_identity(
    *,
    store: PaperAtlasBuildStore,
    request_sha256: str,
    dependencies: AuthoritativeDependencySnapshot,
    policy_sha256: str,
    frontier: BlackboardFrontier,
) -> BuildIdentitySelection:
    candidates = [
        state
        for state in _states(store)
        if state.request_sha256 == request_sha256
        and state.dependency_sha256 == dependencies.dependency_sha256
        and state.policy_sha256 == policy_sha256
    ]
    exact = [
        state
        for state in candidates
        if state.current_frontier == frontier
        and not (
            state.lifecycle == "interrupted"
            and state.retry_disposition == "successor_required"
        )
    ]
    if exact:
        state = max(exact, key=lambda item: item.revision)
        return BuildIdentitySelection(
            build_id=state.build_id,
            predecessor_build_id=state.predecessor_build_id,
            existing_state=state,
        )
    predecessor = max(
        (
            state
            for state in _states(store)
            if state.request_sha256 == request_sha256
        ),
        key=lambda item: (
            item.current_frontier.sequence_no,
            item.revision,
            item.build_id,
        ),
        default=None,
    )
    predecessor_id = predecessor.build_id if predecessor else None
    identity = {
        "dossier_id": dependencies.seed_artifact.dossier_id,
        "focal_paper_id": dependencies.seed_artifact.focal_paper_id,
        "seed_version_id": dependencies.seed_version_id,
        "seed_content_sha256": dependencies.seed_content_sha256,
        "dependency_sha256": dependencies.dependency_sha256,
        "policy_sha256": policy_sha256,
        "initial_blackboard_frontier_sha256": frontier.snapshot_sha256,
        "predecessor_build_id": predecessor_id,
    }
    return BuildIdentitySelection(
        build_id="paper-atlas-build-" + digest(identity)[:24],
        predecessor_build_id=predecessor_id,
        existing_state=None,
    )


__all__ = ["BuildIdentitySelection", "select_build_identity"]
