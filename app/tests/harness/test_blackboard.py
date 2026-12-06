from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import ContextBudget, Observation, TaskGraph, TaskNode


def _observation(observation_id: str, evidence_id: str = "ev_primary") -> Observation:
    return Observation(
        dossier_id="dossier_1",
        observation_id=observation_id,
        evidence_ids=(evidence_id,),
        chunk_id=f"chunk_{observation_id}",
        text=f"Evidence text for {observation_id}.",
        source_ref="doc_1",
    )


def test_blackboard_is_append_only_dossier_scoped_and_snapshots_exact_sequence(tmp_path: Path) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    first = blackboard.append_observation(_observation("obs_1"))
    second = blackboard.append_observation(_observation("obs_2"))
    blackboard.append_observation(
        Observation(
            dossier_id="dossier_2",
            observation_id="obs_other",
            evidence_ids=("ev_other",),
            chunk_id="chunk_other",
            text="Other dossier text.",
            source_ref="doc_other",
        )
    )

    snapshot = blackboard.snapshot("dossier_1", sequence_no=first)
    current = blackboard.snapshot("dossier_1")

    assert (first, second) == (1, 2)
    assert snapshot.sequence_no == 1
    assert tuple(item.observation_id for item in snapshot.observations) == ("obs_1",)
    assert current.sequence_no == 3
    assert tuple(item.observation_id for item in current.observations) == ("obs_1", "obs_2")
    assert all(item.dossier_id == "dossier_1" for item in current.observations)
    with pytest.raises(ValueError, match="append-only"):
        blackboard.append_observation(_observation("obs_1"))


def test_blackboard_resume_uses_atomic_metadata_and_replays_jsonl_deterministically(tmp_path: Path) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    blackboard.append_observation(_observation("obs_1"))
    reopened = ResearchBlackboard(tmp_path)
    assert reopened.snapshot("dossier_1").sequence_no == 1

    assert reopened.append_observation(_observation("obs_2")) == 2
    metadata = json.loads((tmp_path / "blackboard-meta.json").read_text(encoding="utf-8"))
    events = (tmp_path / "blackboard.jsonl").read_text(encoding="utf-8").splitlines()
    assert metadata["last_sequence_no"] == 2
    assert len(events) == 2
    assert "Evidence text" not in (tmp_path / "blackboard.log.jsonl").read_text(encoding="utf-8")


def test_blackboard_ensure_observation_is_idempotent_but_rejects_identity_collision(
    tmp_path: Path,
) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    observation = _observation("obs_1")

    assert blackboard.ensure_observation(observation) == 1
    assert blackboard.ensure_observation(observation) == 1
    assert len((tmp_path / "blackboard.jsonl").read_text(encoding="utf-8").splitlines()) == 1

    conflicting = Observation(
        dossier_id=observation.dossier_id,
        observation_id=observation.observation_id,
        evidence_ids=observation.evidence_ids,
        chunk_id=observation.chunk_id,
        text="Different evidence text.",
        source_ref=observation.source_ref,
    )
    with pytest.raises(ValueError, match="identity collision"):
        blackboard.ensure_observation(conflicting)

    with pytest.raises(ValueError, match="append-only"):
        blackboard.append_observation(observation)


def test_blackboard_rejects_historical_jsonl_mutation_on_reopen(tmp_path: Path) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    blackboard.append_observation(_observation("obs_1"))
    blackboard.append_observation(_observation("obs_2"))
    event_path = tmp_path / "blackboard.jsonl"
    event_path.write_text(
        event_path.read_text(encoding="utf-8").replace("Evidence text", "Altered text", 1),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="hash chain"):
        ResearchBlackboard(tmp_path)


def test_blackboard_metadata_anchor_rejects_recomputed_historical_chain(tmp_path: Path) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    blackboard.append_observation(_observation("obs_1"))
    event_path = tmp_path / "blackboard.jsonl"
    event = json.loads(event_path.read_text(encoding="utf-8"))
    event["observation"]["text"] = "Altered evidence with a recomputed event hash."
    event["event_sha256"] = blackboard._event_sha256(event)
    event_path.write_text(json.dumps(event, sort_keys=True) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="metadata hash anchor"):
        ResearchBlackboard(tmp_path)


def test_blackboard_allocates_only_from_exact_dossier_snapshot(tmp_path: Path) -> None:
    blackboard = ResearchBlackboard(tmp_path)
    first = blackboard.append_observation(_observation("obs_1"))
    blackboard.append_observation(_observation("obs_2"))
    task = TaskNode(
        task_id="task_1",
        dossier_id="dossier_1",
        objective="Read primary evidence.",
        evidence_ids=("ev_primary",),
    )

    envelope = blackboard.allocate(task, ContextBudget(max_chars=100, max_chunks=3), sequence_no=first)

    assert envelope.sequence_no == first
    assert tuple(chunk.chunk_id for chunk in envelope.chunks) == ("chunk_obs_1",)


def test_observations_and_tasks_are_frozen_and_validate_dossier_boundaries(tmp_path: Path) -> None:
    observation = _observation("obs_1")
    with pytest.raises(AttributeError):
        observation.text = "mutated"  # type: ignore[misc]
    with pytest.raises(ValueError, match="dossier_id"):
        blackboard = ResearchBlackboard(tmp_path)
        blackboard.append_observation(observation)
        blackboard.allocate(
            TaskNode(task_id="task", dossier_id="different", objective="Read", evidence_ids=("ev_primary",)),
            ContextBudget(max_chars=100, max_chunks=1),
        )


@pytest.mark.parametrize(
    ("nodes", "message"),
    [
        (
            (
                TaskNode("task_1", "dossier_1", "Read", parent_task_id="task_1", depth=1),
            ),
            "cannot parent itself",
        ),
        (
            (
                TaskNode("task_1", "dossier_1", "Read", parent_task_id="task_2", depth=1),
                TaskNode("task_2", "dossier_1", "Read", parent_task_id="task_1", depth=2),
            ),
            "cycle",
        ),
        (
            (
                TaskNode("task_1", "dossier_1", "Read", depth=0),
                TaskNode("task_2", "dossier_1", "Read", parent_task_id="task_1", depth=2),
            ),
            "depth",
        ),
    ],
)
def test_task_graph_rejects_invalid_parent_relationships(
    nodes: tuple[TaskNode, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        TaskGraph(graph_id="graph_1", dossier_id="dossier_1", nodes=nodes)
