from __future__ import annotations

import json
import hashlib
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import getinfo.microkernel.simulation as simulation
from getinfo.microkernel.models import ProcessState
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.microkernel.simulation import (
    BOOT_STATE_DB_NAME,
    BootArtifactReviewError,
    run_boot_simulation,
)


EXPECTED_EVENT_TYPES = (
    "interrupt.observed",
    "interrupt.queued",
    "process.created",
    "lease.issued",
    "process.running",
    "context.allocated",
    "director.workflow_planned",
    "child.requested",
    "child.completed_validated",
    "critic.research_gap_found",
    "research.researched_again",
    "hypothesis.proposed",
    "experiment.executed",
    "experiment.metric_evaluated",
    "artifact.reviewed",
    "system_improvement.proposed",
    "process.completed_validated",
)

CHILD_ROLES = (
    "evidence_analyst",
    "critic",
    "followup_research",
    "experiment",
    "artifact_review",
    "system_improvement",
)
CRASH_BOUNDARIES = (
    "director.before_dispatch",
    "director.after_dispatch",
    "director.before_receipt_persist",
    "director.after_receipt_persist",
    *(
        f"worker.{role}.{boundary}"
        for role in CHILD_ROLES
        for boundary in (
            "before_dispatch",
            "after_dispatch",
            "before_receipt_persist",
            "after_receipt_persist",
        )
    ),
)
EXPECTED_DIRECTOR_REQUEST_IDS = {"request_boot_director"}
EXPECTED_WORKER_REQUEST_IDS = {f"request_boot_{role}" for role in CHILD_ROLES}
AMBIGUOUS_INVOCATION_BOUNDARIES = (
    (
        "director",
        None,
        "director.after_invoke_return_before_result_persist",
    ),
    *(
        (
            "worker",
            role,
            f"worker.{role}.after_invoke_return_before_result_persist",
        )
        for role in CHILD_ROLES
    ),
)
LIVE_WORKER_FORBIDDEN_PAYLOADS = (
    ("evidence_analyst", {"nested": {"origin": "simulation"}}),
    ("critic", {"nested": {"origin": "fixture"}}),
    ("followup_research", {"nested": {"provider": "fallback"}}),
    ("experiment", {"nested": {"provenance": "synthetic"}}),
    ("artifact_review", {"nested": {"_simulation_only": True}}),
    (
        "system_improvement",
        {"nested": [{"source_type": "simulation"}]},
    ),
)


def _load_json(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    values = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert all(isinstance(value, dict) for value in values)
    return values


def _recomputed_recall(result: dict[str, object], relevant_ids: set[str]) -> float:
    retrieved = result["retrieved_evidence_ids"]
    assert isinstance(retrieved, list)
    return round(len(set(retrieved) & relevant_ids) / len(relevant_ids), 6)


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _witness_path(root: Path) -> Path:
    return root / simulation._BOOT_PROBE_NAME


def _load_witness_events(root: Path) -> list[dict[str, object]]:
    path = _witness_path(root)
    text = path.read_text(encoding="utf-8")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        events = [json.loads(line) for line in text.splitlines()]
        assert all(isinstance(event, dict) for event in events)
        return events
    if isinstance(document, dict) and "event_type" in document:
        return [document]
    assert isinstance(document, dict)
    events: list[dict[str, object]] = []
    for kind in ("director", "worker"):
        requests = document.get(f"{kind}_requests")
        assert isinstance(requests, list)
        events.extend(
            {
                "event_type": "invocation.intent",
                "kind": kind,
                "request_id": str(request_id),
            }
            for request_id in requests
        )
    return events


def _raw_occurrences(
    root: Path,
    *,
    kind: str | None = None,
    request_id: str | None = None,
) -> list[dict[str, object]]:
    return [
        event
        for event in _load_witness_events(root)
        if event.get("event_type") == "invocation.intent"
        and (kind is None or event.get("kind") == kind)
        and (request_id is None or event.get("request_id") == request_id)
    ]


def _probe_request_ids(root: Path) -> tuple[set[str], set[str]]:
    return (
        {
            str(event["request_id"])
            for event in _raw_occurrences(root, kind="director")
        },
        {
            str(event["request_id"])
            for event in _raw_occurrences(root, kind="worker")
        },
    )


def _rewrite_witness_events(path: Path, events: list[dict[str, object]]) -> None:
    previous_hash = ""
    for sequence_no, event in enumerate(events, start=1):
        event["schema_version"] = 2
        event["sequence_no"] = sequence_no
        event["previous_event_sha256"] = previous_hash
        event_payload = {
            name: value
            for name, value in event.items()
            if name != "event_sha256"
        }
        event["event_sha256"] = _canonical_sha256(event_payload)
        previous_hash = str(event["event_sha256"])
    path.write_text(
        "".join(
            json.dumps(
                event,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
            for event in events
        ),
        encoding="utf-8",
    )


def _tamper_cached_worker_result(
    root: Path,
    role: str,
    forbidden_payload: dict[str, object],
) -> None:
    path = _witness_path(root)
    text = path.read_text(encoding="utf-8")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        events = [json.loads(line) for line in text.splitlines()]
        request_id = f"request_boot_{role}"
        result_event = next(
            event
            for event in events
            if event.get("event_type") == "invocation.result"
            and event.get("kind") == "worker"
            and event.get("request_id") == request_id
        )
        result = result_event.get("result")
        assert isinstance(result, dict)
        output = result.get("output")
        assert isinstance(output, dict)
        output["reviewer_reproduction"] = forbidden_payload
        result_event["result_sha256"] = _canonical_sha256(result)
        _rewrite_witness_events(path, events)
        return
    assert isinstance(document, dict)
    worker_results = document.get("worker_results")
    assert isinstance(worker_results, dict)
    result = worker_results[f"request_boot_{role}"]
    assert isinstance(result, dict)
    output = result.get("output")
    assert isinstance(output, dict)
    output["reviewer_reproduction"] = forbidden_payload
    path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _append_duplicate_raw_occurrence(root: Path) -> None:
    path = _witness_path(root)
    text = path.read_text(encoding="utf-8")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        events = [json.loads(line) for line in text.splitlines()]
        events.append(
            {
                "event_type": "invocation.intent",
                "kind": "director",
                "occurrence_id": "reviewer_duplicate_director_occurrence",
                "request_id": "request_boot_director",
            }
        )
        _rewrite_witness_events(path, events)
        return
    assert isinstance(document, dict)
    requests = document.get("director_requests")
    assert isinstance(requests, list)
    requests.append("request_boot_director")
    path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _tamper_persisted_worker_output(
    root: Path,
    role: str,
    forbidden_payload: dict[str, object],
) -> None:
    with sqlite3.connect(root / BOOT_STATE_DB_NAME) as connection:
        row = connection.execute(
            """
            SELECT event.id, event.payload_json
            FROM research_process_events AS event
            JOIN research_processes AS process ON process.id = event.process_id
            WHERE event.event_type = ?
              AND json_extract(process.raw_json, '$.raw.boot_role') = ?
            """,
            ("boot.worker_receipt_persisted", role),
        ).fetchone()
        assert row is not None
        payload = json.loads(str(row[1]))
        output = payload.get("output")
        assert isinstance(output, dict)
        output["reviewer_reproduction"] = forbidden_payload
        payload["output_sha256"] = _canonical_sha256(output)
        connection.execute(
            "UPDATE research_process_events SET payload_json = ? WHERE id = ?",
            (json.dumps(payload, sort_keys=True), str(row[0])),
        )
        connection.commit()


def _worker_receipt_count(root: Path, role: str) -> int:
    with sqlite3.connect(root / BOOT_STATE_DB_NAME) as connection:
        row = connection.execute(
            """
            SELECT COUNT(*)
            FROM research_process_events AS event
            JOIN research_processes AS process ON process.id = event.process_id
            WHERE event.event_type = ?
              AND json_extract(process.raw_json, '$.raw.boot_role') = ?
            """,
            ("boot.worker_receipt_persisted", role),
        ).fetchone()
    assert row is not None
    return int(row[0])


def _assert_request_is_bound_before_invocation(root: Path, request_id: str) -> None:
    events = _load_witness_events(root)
    intent = next(
        event
        for event in events
        if event.get("event_type") == "invocation.intent"
        and event.get("request_id") == request_id
    )
    with sqlite3.connect(root / BOOT_STATE_DB_NAME) as connection:
        rows = connection.execute(
            """
            SELECT process_id, payload_json
            FROM research_process_events
            WHERE event_type = ?
            ORDER BY sequence_no
            """,
            (simulation._INVOCATION_BINDING_EVENT,),
        ).fetchall()
    payloads = [
        (str(process_id), json.loads(str(payload_json)))
        for process_id, payload_json in rows
    ]
    process_id, binding = next(
        item for item in payloads if item[1].get("request_id") == request_id
    )
    for name in (
        "kind",
        "occurrence_id",
        "process_id",
        "request_id",
        "root_process_id",
        "run_id",
        "witness_generation_id",
    ):
        assert binding[name] == intent[name]
    sequence_no = int(intent["sequence_no"])
    assert process_id == binding["process_id"]
    assert binding["intent_sequence_no"] == sequence_no
    assert binding["witness_event_cardinality"] == sequence_no
    assert binding["intent_head_sha256"] == intent["event_sha256"]
    assert binding["intent_cardinality"] == sum(
        1
        for event in events[:sequence_no]
        if event.get("event_type") == "invocation.intent"
    )


def _track_physical_invocations(
    monkeypatch: pytest.MonkeyPatch,
    *,
    before_call: Callable[[str, str], None] | None = None,
) -> list[tuple[str, str]]:
    physical_calls: list[tuple[str, str]] = []
    original_director = simulation._BootDirector._dispatch_output
    original_worker = simulation._BootSession._produce_worker

    def tracked_director(
        director: object,
        dossier_snapshot: object,
    ) -> dict[str, object]:
        if before_call is not None:
            before_call("director", "request_boot_director")
        physical_calls.append(("director", "request_boot_director"))
        return original_director(director, dossier_snapshot)

    def tracked_worker(
        session: object,
        worker_role: str,
        process: object,
    ) -> dict[str, object]:
        request_id = f"request_boot_{worker_role}"
        if before_call is not None:
            before_call("worker", request_id)
        physical_calls.append(("worker", request_id))
        return dict(original_worker(session, worker_role, process))

    monkeypatch.setattr(
        simulation._BootDirector,
        "_dispatch_output",
        tracked_director,
    )
    monkeypatch.setattr(
        simulation._BootSession,
        "_produce_worker",
        tracked_worker,
    )
    return physical_calls


def _passing_live_output(**kwargs: object) -> dict[str, object]:
    operation = kwargs["operation"]
    provenance = {
        "_ai": {
            "status": "pass",
            "provider": "codex",
            "model": "gpt-test",
            "agent_id": f"boot-{operation}",
        }
    }
    if operation == "director":
        return {
            **provenance,
            "objective": "Bounded live-provider boot",
            "workflow_summary": "Use the six contracted child processes.",
            "bounded_questions": ["Which mechanism explains the gain?"],
        }
    return {
        **provenance,
        "bounded_follow_up_question": "Which mechanism explains the gain?",
        "gap_summary": "Mechanism evidence is required.",
        "requested_evidence_id": "evidence_boot_mechanism",
    }


def _rewrite_blackboard_with_valid_hashes(
    root: Path,
    mutate: Callable[[list[dict[str, object]]], None],
) -> None:
    state_dir = root / ".microkernel-boot-blackboard"
    events_path = state_dir / "blackboard.jsonl"
    events = [json.loads(line) for line in events_path.read_text().splitlines()]
    assert all(isinstance(event, dict) for event in events)
    mutate(events)
    previous_hash = ""
    for sequence_no, event in enumerate(events, start=1):
        event["sequence_no"] = sequence_no
        event["previous_event_sha256"] = previous_hash
        event["event_sha256"] = _canonical_sha256(
            {
                "sequence_no": sequence_no,
                "previous_event_sha256": previous_hash,
                "observation": event["observation"],
            }
        )
        previous_hash = str(event["event_sha256"])
    events_path.write_text(
        "".join(
            json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n"
            for event in events
        ),
        encoding="utf-8",
    )
    dossiers = {
        str(event["observation"]["dossier_id"]): int(event["sequence_no"])
        for event in events
    }
    (state_dir / "blackboard-meta.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "last_sequence_no": len(events),
                "last_event_sha256": previous_hash,
                "dossiers": dossiers,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
    )


def _tamper_experiment(
    root: Path,
    mutate: Callable[[dict[str, object]], None],
) -> None:
    with sqlite3.connect(root / BOOT_STATE_DB_NAME) as connection:
        row = connection.execute(
            "SELECT checkpoint_json FROM research_processes WHERE id = ?",
            ("process_boot_experiment",),
        ).fetchone()
        assert row is not None
        checkpoint = json.loads(str(row[0]))
        experiment = checkpoint.get("experiment")
        if isinstance(experiment, dict):
            mutate(experiment)
            connection.execute(
                "UPDATE research_processes SET checkpoint_json = ? WHERE id = ?",
                (json.dumps(checkpoint, sort_keys=True), "process_boot_experiment"),
            )
            connection.commit()
            return

        event_row = connection.execute(
            """
            SELECT id, payload_json
            FROM research_process_events
            WHERE process_id = ? AND event_type = ?
            """,
            ("process_boot_experiment", "boot.worker_receipt_persisted"),
        ).fetchone()
        assert event_row is not None
        payload = json.loads(str(event_row[1]))
        output = payload.get("output")
        assert isinstance(output, dict)
        experiment = output.get("experiment")
        assert isinstance(experiment, dict)
        mutate(experiment)
        payload["output_sha256"] = _canonical_sha256(output)
        connection.execute(
            "UPDATE research_process_events SET payload_json = ? WHERE id = ?",
            (json.dumps(payload, sort_keys=True), str(event_row[0])),
        )
        connection.commit()


def test_boot_simulation_exercises_complete_microkernel_route(tmp_path: Path) -> None:
    manifest = run_boot_simulation(tmp_path)

    assert manifest.status == "completed_validated"
    assert manifest.simulation_only is True
    assert manifest.event_types == EXPECTED_EVENT_TYPES
    assert manifest.child_process_count >= 2
    assert manifest.critic_revision_count >= 1
    assert manifest.experiment_decision in {"keep", "revert", "revise", "proposal"}
    assert manifest.output_paths == tuple(sorted(manifest.output_paths))

    output_paths = tuple(Path(value) for value in manifest.output_paths)
    assert {path.name for path in output_paths} == {
        "microkernel-boot-manifest.json",
        "microkernel-process-tree.json",
        "microkernel-timeline.jsonl",
        "microkernel-boot-report.md",
    }
    assert all(path.is_file() for path in output_paths)

    manifest_artifact = _load_json(tmp_path / "microkernel-boot-manifest.json")
    process_tree = _load_json(tmp_path / "microkernel-process-tree.json")
    timeline = _load_jsonl(tmp_path / "microkernel-timeline.jsonl")
    report = (tmp_path / "microkernel-boot-report.md").read_text(encoding="utf-8")

    assert tuple(row["event_type"] for row in timeline) == manifest.event_types
    assert manifest_artifact["canonical_state_sha256"] == manifest.canonical_state_sha256
    assert process_tree["canonical_state_sha256"] == manifest.canonical_state_sha256
    assert "completed_validated" in report
    assert "retrieval_exact_claim_v1" in report
    assert "Stage A proposal only" in report

    experiments = process_tree["experiments"]
    assert isinstance(experiments, list) and len(experiments) == 1
    experiment = experiments[0]
    assert isinstance(experiment, dict)
    inputs = experiment["inputs"]
    assert isinstance(inputs, dict)
    raw_observations = inputs["raw_observations"]
    relevant = inputs["relevant_evidence_ids"]
    assert isinstance(raw_observations, list) and raw_observations
    assert isinstance(relevant, list) and relevant
    relevant_ids = set(relevant)
    observation_ids = {row["evidence_id"] for row in raw_observations}
    assert relevant_ids <= observation_ids

    results = experiment["results"]
    assert isinstance(results, dict)
    baseline = results["baseline"]
    candidate = results["candidate"]
    assert isinstance(baseline, dict) and isinstance(candidate, dict)
    assert baseline["recall"] == _recomputed_recall(baseline, relevant_ids)
    assert candidate["recall"] == _recomputed_recall(candidate, relevant_ids)
    assert candidate["recall"] > baseline["recall"]


def test_every_child_completes_only_through_an_anchored_runtime_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_update = SQLMicrokernelRepository.update_process

    def reject_direct_child_terminal_write(
        repository: SQLMicrokernelRepository,
        process: object,
        **kwargs: object,
    ) -> object:
        current = repository.get_process(process.id)
        if (
            current.parent_process_id is not None
            and current.state is not ProcessState.COMPLETED_VALIDATED
            and process.state is ProcessState.COMPLETED_VALIDATED
        ):
            raise AssertionError("child terminal state bypassed receipt reconciliation")
        return original_update(repository, process, **kwargs)

    monkeypatch.setattr(
        SQLMicrokernelRepository,
        "update_process",
        reject_direct_child_terminal_write,
    )

    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    process_tree = _load_json(tmp_path / "microkernel-process-tree.json")
    processes = process_tree["processes"]
    events = process_tree["events"]
    assert isinstance(processes, list) and isinstance(events, list)
    children = [
        process
        for process in processes
        if process["parent_process_id"] == manifest.root_process_id
    ]
    assert {process["raw"]["boot_role"] for process in children} == set(CHILD_ROLES)
    for child in children:
        checkpoint = child["checkpoint"]
        receipt = checkpoint["orchestration_receipt"]
        assert receipt["process_id"] == child["process_id"]
        assert receipt["run_id"] == checkpoint["orchestration_run_id"]
        assert receipt["attempt_id"] == checkpoint["attempt_id"]
        assert receipt["blackboard_anchor"] == checkpoint["blackboard_anchor"]
        assert receipt["context_receipt_sha256"] == checkpoint["context_receipt_sha256"]
        reconciled = [
            event
            for event in events
            if event["process_id"] == child["process_id"]
            and event["event_type"] == "orchestration.receipt_reconciled"
        ]
        assert len(reconciled) == 1


def test_all_dispatch_crash_boundaries_resume_exact_request_ids_once(
    tmp_path: Path,
) -> None:
    fresh = run_boot_simulation(tmp_path / "fresh")
    fresh_ids = _probe_request_ids(tmp_path / "fresh")
    assert fresh_ids == (EXPECTED_DIRECTOR_REQUEST_IDS, EXPECTED_WORKER_REQUEST_IDS)

    for index, boundary in enumerate(CRASH_BOUNDARIES):
        root = tmp_path / f"restart-{index:02d}"
        interrupted = run_boot_simulation(root, stop_after_event=boundary)
        assert interrupted.status == "interrupted_resumable", boundary

        resumed = run_boot_simulation(root)
        assert resumed.status == "completed_validated", boundary
        assert resumed.canonical_state_sha256 == fresh.canonical_state_sha256, boundary
        assert _probe_request_ids(root) == fresh_ids, boundary
        assert resumed.director_invocation_count == len(EXPECTED_DIRECTOR_REQUEST_IDS)
        assert resumed.worker_invocation_count == len(EXPECTED_WORKER_REQUEST_IDS)
        assert resumed.duplicate_syscall_count == 0
        assert resumed.open_reservation_count == 0


def test_boot_simulation_resumes_after_injected_restart(tmp_path: Path) -> None:
    interrupted = run_boot_simulation(tmp_path, stop_after_event="child.requested")
    assert interrupted.status == "interrupted_resumable"

    resumed = run_boot_simulation(tmp_path)
    fresh = run_boot_simulation(tmp_path / "fresh")

    assert resumed.canonical_state_sha256 == fresh.canonical_state_sha256
    assert resumed.duplicate_syscall_count == 0
    assert resumed.director_invocation_count == 1
    assert resumed.worker_invocation_count == fresh.worker_invocation_count
    assert resumed.open_reservation_count == 0


@pytest.mark.parametrize(
    ("kind", "role", "boundary"),
    AMBIGUOUS_INVOCATION_BOUNDARIES,
)
def test_invoke_return_result_persist_gap_blocks_without_reinvocation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    role: str | None,
    boundary: str,
) -> None:
    physical_calls = _track_physical_invocations(monkeypatch)

    interrupted = run_boot_simulation(tmp_path, stop_after_event=boundary)
    assert interrupted.status == "interrupted_resumable"
    request_id = "request_boot_director" if role is None else f"request_boot_{role}"
    assert len(_raw_occurrences(tmp_path, kind=kind, request_id=request_id)) == 1
    assert physical_calls.count((kind, request_id)) == 1

    resumed = run_boot_simulation(tmp_path)
    assert resumed.status == "blocked_unknown_external_outcome"
    assert len(_raw_occurrences(tmp_path, kind=kind, request_id=request_id)) == 1
    assert physical_calls.count((kind, request_id)) == 1
    assert resumed.director_invocation_count == len(
        _raw_occurrences(tmp_path, kind="director")
    )
    assert resumed.worker_invocation_count == len(
        _raw_occurrences(tmp_path, kind="worker")
    )

    replayed = run_boot_simulation(tmp_path)
    assert replayed.status == "blocked_unknown_external_outcome"
    assert len(_raw_occurrences(tmp_path, kind=kind, request_id=request_id)) == 1
    assert physical_calls.count((kind, request_id)) == 1


def test_pending_director_witness_deletion_never_reinvokes_or_recreates_witness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    physical_calls = _track_physical_invocations(
        monkeypatch,
        before_call=lambda _kind, request_id: (
            _assert_request_is_bound_before_invocation(tmp_path, request_id)
        ),
    )
    boundary = "director.after_invoke_return_before_result_persist"

    interrupted = run_boot_simulation(tmp_path, stop_after_event=boundary)
    assert interrupted.status == "interrupted_resumable"
    assert physical_calls.count(("director", "request_boot_director")) == 1
    witness_path = _witness_path(tmp_path)
    witness_path.unlink()

    with pytest.raises(BootArtifactReviewError, match="witness.*bind|bind.*witness"):
        run_boot_simulation(tmp_path)

    assert physical_calls.count(("director", "request_boot_director")) == 1
    assert not witness_path.exists()


def test_pending_worker_witness_truncation_to_valid_prefix_never_reinvokes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    physical_calls = _track_physical_invocations(
        monkeypatch,
        before_call=lambda _kind, request_id: (
            _assert_request_is_bound_before_invocation(tmp_path, request_id)
        ),
    )
    role = "critic"
    request_id = f"request_boot_{role}"
    boundary = f"worker.{role}.after_invoke_return_before_result_persist"

    interrupted = run_boot_simulation(tmp_path, stop_after_event=boundary)
    assert interrupted.status == "interrupted_resumable"
    assert physical_calls.count(("worker", request_id)) == 1
    witness_path = _witness_path(tmp_path)
    events = _load_witness_events(tmp_path)
    assert events[-1]["event_type"] == "invocation.intent"
    assert events[-1]["request_id"] == request_id
    _rewrite_witness_events(witness_path, events[:-1])
    truncated = witness_path.read_bytes()

    with pytest.raises(BootArtifactReviewError, match="witness.*bind|bind.*witness"):
        run_boot_simulation(tmp_path)

    assert physical_calls.count(("worker", request_id)) == 1
    assert witness_path.read_bytes() == truncated


def test_valid_witness_prefix_copied_into_empty_root_is_never_adopted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    physical_calls = _track_physical_invocations(monkeypatch)
    donor = tmp_path / "donor"
    recipient = tmp_path / "recipient"

    interrupted = run_boot_simulation(
        donor,
        stop_after_event="director.after_dispatch",
    )
    assert interrupted.status == "interrupted_resumable"
    recipient.mkdir()
    shutil.copyfile(_witness_path(donor), _witness_path(recipient))
    copied = _witness_path(recipient).read_bytes()
    calls_before_recovery = list(physical_calls)

    with pytest.raises(BootArtifactReviewError, match="witness.*bind|bind.*witness"):
        run_boot_simulation(recipient)

    assert physical_calls == calls_before_recovery
    assert _witness_path(recipient).read_bytes() == copied


@pytest.mark.parametrize(
    ("identity_field", "replacement"),
    (
        ("witness_generation_id", "witness-generation-from-another-boot"),
        ("root_process_id", "process_wrong_root"),
        ("run_id", "run_wrong_boot"),
    ),
)
def test_pending_witness_with_wrong_repository_identity_never_reinvokes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    identity_field: str,
    replacement: str,
) -> None:
    physical_calls = _track_physical_invocations(monkeypatch)
    boundary = "director.after_invoke_return_before_result_persist"

    interrupted = run_boot_simulation(tmp_path, stop_after_event=boundary)
    assert interrupted.status == "interrupted_resumable"
    assert physical_calls.count(("director", "request_boot_director")) == 1
    witness_path = _witness_path(tmp_path)
    events = _load_witness_events(tmp_path)
    assert events
    for event in events:
        event[identity_field] = replacement
    _rewrite_witness_events(witness_path, events)
    replaced = witness_path.read_bytes()

    with pytest.raises(BootArtifactReviewError, match="witness.*bind|bind.*witness"):
        run_boot_simulation(tmp_path)

    assert physical_calls.count(("director", "request_boot_director")) == 1
    assert witness_path.read_bytes() == replaced


@pytest.mark.parametrize("mutation", ("missing", "corrupt", "replaced"))
def test_completed_review_requires_intact_invocation_witness(
    tmp_path: Path,
    mutation: str,
) -> None:
    completed_root = tmp_path / "completed"
    completed = run_boot_simulation(completed_root)
    assert completed.status == "completed_validated"
    witness_path = _witness_path(completed_root)

    if mutation == "missing":
        witness_path.unlink()
    elif mutation == "corrupt":
        witness_path.write_text("{not-valid-json\n", encoding="utf-8")
    else:
        replacement_root = tmp_path / "replacement"
        interrupted = run_boot_simulation(
            replacement_root,
            stop_after_event="worker.critic.after_dispatch",
        )
        assert interrupted.status == "interrupted_resumable"
        shutil.copyfile(_witness_path(replacement_root), witness_path)

    with pytest.raises(BootArtifactReviewError, match="invocation witness|witness"):
        run_boot_simulation(completed_root)


def test_completed_review_rejects_duplicate_raw_invocation_occurrence(
    tmp_path: Path,
) -> None:
    completed = run_boot_simulation(tmp_path)
    assert completed.status == "completed_validated"

    _append_duplicate_raw_occurrence(tmp_path)

    with pytest.raises(BootArtifactReviewError, match="invocation witness|occurrence"):
        run_boot_simulation(tmp_path)


def test_invocation_witness_digest_is_bound_into_canonical_output(
    tmp_path: Path,
) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    manifest_payload = _load_json(tmp_path / "microkernel-boot-manifest.json")
    process_tree = _load_json(tmp_path / "microkernel-process-tree.json")
    witness = process_tree["invocation_witness"]
    assert isinstance(witness, dict)
    events = witness["events"]
    assert isinstance(events, list)
    witness_payload = {"schema_version": 2, "events": events}
    assert witness["witness_sha256"] == _canonical_sha256(witness_payload)
    assert manifest_payload["invocation_witness_sha256"] == witness["witness_sha256"]
    assert manifest.invocation_witness_sha256 == witness["witness_sha256"]

    canonical_snapshot = {
        name: value
        for name, value in process_tree.items()
        if name not in {"canonical_state_sha256", "root_process_id"}
    }
    assert manifest.canonical_state_sha256 == _canonical_sha256(canonical_snapshot)


def test_final_review_rejects_receipt_witness_mismatch_after_semantic_checks(
    tmp_path: Path,
) -> None:
    completed = run_boot_simulation(tmp_path)
    assert completed.status == "completed_validated"

    _tamper_persisted_worker_output(
        tmp_path,
        "evidence_analyst",
        {"note": "receipt-only-tamper"},
    )

    with pytest.raises(
        BootArtifactReviewError,
        match="worker receipt does not match invocation witness",
    ):
        run_boot_simulation(tmp_path)


def test_completed_artifacts_fail_review_when_persisted_evidence_is_removed(
    tmp_path: Path,
) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    with sqlite3.connect(tmp_path / BOOT_STATE_DB_NAME) as connection:
        connection.execute(
            "UPDATE research_processes SET evidence_ids_json = ? WHERE id = ?",
            (json.dumps(["evidence_boot_primary"]), manifest.root_process_id),
        )
        connection.commit()

    with pytest.raises(BootArtifactReviewError, match="required evidence"):
        run_boot_simulation(tmp_path)


def test_completed_artifacts_fail_when_persisted_blackboard_is_deleted(
    tmp_path: Path,
) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    shutil.rmtree(tmp_path / ".microkernel-boot-blackboard")

    with pytest.raises(BootArtifactReviewError, match="blackboard"):
        run_boot_simulation(tmp_path)


def test_completed_artifacts_fail_after_self_consistent_blackboard_tampering(
    tmp_path: Path,
) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    def alter_passage(events: list[dict[str, object]]) -> None:
        observation = events[0]["observation"]
        assert isinstance(observation, dict)
        observation["text"] = "Tampered passage with a newly valid local hash chain."

    _rewrite_blackboard_with_valid_hashes(tmp_path, alter_passage)

    with pytest.raises(BootArtifactReviewError, match="blackboard|observation|passage"):
        run_boot_simulation(tmp_path)


@pytest.mark.parametrize(
    ("path", "tampered_value"),
    (
        (("inputs", "baseline_id"), "wrong_baseline"),
        (("inputs", "candidate_id"), "wrong_candidate"),
        (("results", "baseline", "policy_id"), "wrong_baseline"),
        (("results", "candidate", "policy_id"), "wrong_candidate"),
        (("results", "baseline", "relevant_hit_count"), 99),
        (("results", "candidate", "retrieved_evidence_ids"), []),
        (("results", "baseline", "recall"), 0.75),
        (("metric", "baseline_recall"), 0.75),
        (("metric", "candidate_recall"), 0.25),
        (("metric", "name"), "precision"),
        (("metric", "delta"), 0.0),
        (("decision",), "revert"),
    ),
)
def test_artifact_review_reconstructs_every_metric_and_decision_field(
    tmp_path: Path,
    path: tuple[str, ...],
    tampered_value: object,
) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"

    def mutate(experiment: dict[str, object]) -> None:
        target = experiment
        for name in path[:-1]:
            nested = target[name]
            assert isinstance(nested, dict)
            target = nested
        target[path[-1]] = tampered_value

    _tamper_experiment(tmp_path, mutate)

    with pytest.raises(BootArtifactReviewError, match="experiment|retrieval|metric|decision"):
        run_boot_simulation(tmp_path)


def test_live_mode_never_falls_back_when_provider_is_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: False)
    monkeypatch.setattr(
        simulation,
        "_invoke_live_model",
        lambda **_kwargs: pytest.fail("unavailable live provider must not be invoked"),
    )

    manifest = run_boot_simulation(tmp_path, live_provider=True)

    assert manifest.status == "blocked_model_unavailable"
    assert manifest.director_invocation_count == 0
    assert manifest.worker_invocation_count == 0


@pytest.mark.parametrize(
    ("forbidden_output", "expected_status"),
    (
        ({"_simulation_only": True}, "failed_quality_gate"),
        ({"origin": "fixture"}, "failed_quality_gate"),
        ({"origin": "simulation"}, "failed_quality_gate"),
        ({"mode": "synthetic"}, "failed_quality_gate"),
        ({"_ai": {"status": "fallback"}}, "blocked_model_unavailable"),
        ({"_ai": {"provider": "codex", "model": "gpt-test"}}, "failed_quality_gate"),
    ),
)
def test_live_mode_rejects_simulation_tagged_model_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    forbidden_output: dict[str, object],
    expected_status: str,
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)
    monkeypatch.setattr(
        simulation,
        "_invoke_live_model",
        lambda **_kwargs: {
            "objective": "Shape-valid but forbidden output",
            "bounded_follow_up_question": "Which mechanism explains the gain?",
            **forbidden_output,
        },
    )

    manifest = run_boot_simulation(tmp_path, live_provider=True)

    assert manifest.status == expected_status
    assert manifest.worker_invocation_count == 0


@pytest.mark.parametrize(
    "forbidden_output",
    (
        {},
        {"_ai": {"status": "pass", "model": "gpt-test"}},
        {"_ai": {"status": "pass", "provider": "codex"}},
        {"_ai": {"status": "pass", "provider": "fixture", "model": "gpt-test"}},
        {
            "origin": "simulation",
            "_ai": {"status": "pass", "provider": "codex", "model": "gpt-test"},
        },
        {
            "provenance": "synthetic",
            "_ai": {"status": "pass", "provider": "codex", "model": "gpt-test"},
        },
    ),
)
def test_live_output_requires_explicit_passing_provider_provenance(
    forbidden_output: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="live|provider|provenance|simulation"):
        simulation._validate_live_model_output(forbidden_output)


def test_live_deterministic_workers_are_explicitly_non_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)

    def passing_live_output(**kwargs: object) -> dict[str, object]:
        operation = kwargs["operation"]
        common = {
            "_ai": {
                "status": "pass",
                "provider": "codex",
                "model": "gpt-test",
                "agent_id": f"boot-{operation}",
            }
        }
        if operation == "director":
            return {
                **common,
                "objective": "Bounded live-provider boot",
                "workflow_summary": "Use the six contracted child processes.",
                "bounded_questions": ["Which mechanism explains the gain?"],
            }
        return {
            **common,
            "bounded_follow_up_question": "Which mechanism explains the gain?",
            "gap_summary": "Mechanism evidence is required.",
            "requested_evidence_id": "evidence_boot_mechanism",
        }

    monkeypatch.setattr(simulation, "_invoke_live_model", passing_live_output)

    manifest = run_boot_simulation(tmp_path, live_provider=True)
    assert manifest.status == "completed_validated"

    process_tree = _load_json(tmp_path / "microkernel-process-tree.json")
    receipts = process_tree["worker_receipts"]
    assert isinstance(receipts, list)
    by_role = {receipt["role"]: receipt for receipt in receipts}
    assert by_role["critic"]["execution_kind"] == "live_provider"
    for role in set(CHILD_ROLES) - {"critic"}:
        assert by_role[role]["execution_kind"] == "deterministic_algorithm"
        assert "provider_provenance" not in by_role[role]


@pytest.mark.parametrize(
    ("role", "forbidden_payload"),
    LIVE_WORKER_FORBIDDEN_PAYLOADS,
)
def test_every_live_worker_rejects_recursive_forbidden_provenance_before_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    forbidden_payload: dict[str, object],
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)
    monkeypatch.setattr(simulation, "_invoke_live_model", _passing_live_output)
    original_worker = simulation._BootSession._produce_worker

    def poisoned_worker(
        session: object,
        worker_role: str,
        process: object,
    ) -> dict[str, object]:
        result = dict(original_worker(session, worker_role, process))
        if worker_role == role:
            output = result.get("output")
            assert isinstance(output, dict)
            output["reviewer_reproduction"] = forbidden_payload
        return result

    monkeypatch.setattr(
        simulation._BootSession,
        "_produce_worker",
        poisoned_worker,
    )

    manifest = run_boot_simulation(tmp_path, live_provider=True)

    assert manifest.status == "failed_quality_gate"
    assert _worker_receipt_count(tmp_path, role) == 0


@pytest.mark.parametrize(
    ("role", "forbidden_payload"),
    LIVE_WORKER_FORBIDDEN_PAYLOADS,
)
def test_every_cached_live_worker_result_revalidates_recursive_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    forbidden_payload: dict[str, object],
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)
    monkeypatch.setattr(simulation, "_invoke_live_model", _passing_live_output)
    interrupted = run_boot_simulation(
        tmp_path,
        live_provider=True,
        stop_after_event=f"worker.{role}.after_dispatch",
    )
    assert interrupted.status == "interrupted_resumable"

    _tamper_cached_worker_result(tmp_path, role, forbidden_payload)
    original_worker = simulation._BootSession._produce_worker

    def reject_target_reinvoke(
        session: object,
        worker_role: str,
        process: object,
    ) -> dict[str, object]:
        if worker_role == role:
            pytest.fail("cached durable invocation must not execute twice")
        return dict(original_worker(session, worker_role, process))

    monkeypatch.setattr(
        simulation._BootSession,
        "_produce_worker",
        reject_target_reinvoke,
    )

    resumed = run_boot_simulation(tmp_path, live_provider=True)

    assert resumed.status == "failed_quality_gate"
    assert _worker_receipt_count(tmp_path, role) == 0
    assert len(
        _raw_occurrences(
            tmp_path,
            kind="worker",
            request_id=f"request_boot_{role}",
        )
    ) == 1


@pytest.mark.parametrize(
    ("role", "forbidden_payload"),
    LIVE_WORKER_FORBIDDEN_PAYLOADS,
)
def test_final_review_revalidates_recursive_provenance_for_every_live_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    forbidden_payload: dict[str, object],
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)
    monkeypatch.setattr(simulation, "_invoke_live_model", _passing_live_output)
    completed = run_boot_simulation(tmp_path, live_provider=True)
    assert completed.status == "completed_validated"

    _tamper_persisted_worker_output(tmp_path, role, forbidden_payload)

    with pytest.raises(
        BootArtifactReviewError,
        match="provenance|forbidden|simulation",
    ):
        run_boot_simulation(tmp_path, live_provider=True)


def test_live_critic_cannot_bypass_provider_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)

    def live_output(**kwargs: object) -> dict[str, object]:
        if kwargs["operation"] == "director":
            return {
                "objective": "Bounded live-provider boot",
                "workflow_summary": "Use the contracted child processes.",
                "bounded_questions": ["Which mechanism explains the gain?"],
                "_ai": {
                    "status": "pass",
                    "provider": "codex",
                    "model": "gpt-test",
                },
            }
        return {
            "bounded_follow_up_question": "Which mechanism explains the gain?",
            "gap_summary": "Mechanism evidence is required.",
            "requested_evidence_id": "evidence_boot_mechanism",
            "origin": "simulation",
            "_ai": {
                "status": "pass",
                "provider": "codex",
                "model": "gpt-test",
            },
        }

    monkeypatch.setattr(simulation, "_invoke_live_model", live_output)

    manifest = run_boot_simulation(tmp_path, live_provider=True)

    assert manifest.status == "failed_quality_gate"
    assert manifest.worker_invocation_count == 2


def test_live_critic_probe_replay_revalidates_provider_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)

    def live_output(**kwargs: object) -> dict[str, object]:
        if kwargs["operation"] == "director":
            return {
                "objective": "Bounded live-provider boot",
                "workflow_summary": "Use the contracted child processes.",
                "bounded_questions": ["Which mechanism explains the gain?"],
                "_ai": {
                    "status": "pass",
                    "provider": "codex",
                    "model": "gpt-test",
                },
            }
        return {
            "bounded_follow_up_question": "Which mechanism explains the gain?",
            "gap_summary": "Mechanism evidence is required.",
            "requested_evidence_id": "evidence_boot_mechanism",
            "_ai": {
                "status": "pass",
                "provider": "codex",
                "model": "gpt-test",
            },
        }

    monkeypatch.setattr(simulation, "_invoke_live_model", live_output)
    interrupted = run_boot_simulation(
        tmp_path,
        live_provider=True,
        stop_after_event="worker.critic.after_dispatch",
    )
    assert interrupted.status == "interrupted_resumable"

    _tamper_cached_worker_result(
        tmp_path,
        "critic",
        {"origin": "simulation"},
    )
    monkeypatch.setattr(
        simulation,
        "_invoke_live_model",
        lambda **_kwargs: pytest.fail("durable request ID must not dispatch twice"),
    )

    resumed = run_boot_simulation(tmp_path, live_provider=True)

    assert resumed.status == "failed_quality_gate"
    assert resumed.director_invocation_count == 1
    assert resumed.worker_invocation_count == 2


def test_live_mode_rejects_persisted_deterministic_model_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deterministic = run_boot_simulation(tmp_path)
    assert deterministic.status == "completed_validated"

    monkeypatch.setattr(simulation, "_live_provider_ready", lambda: True)
    monkeypatch.setattr(
        simulation,
        "_invoke_live_model",
        lambda **_kwargs: pytest.fail(
            "persisted deterministic output must be rejected before live dispatch"
        ),
    )

    manifest = run_boot_simulation(tmp_path, live_provider=True)

    assert manifest.status == "failed_quality_gate"
    assert manifest.simulation_only is True
    assert manifest.director_invocation_count == 1
    assert manifest.worker_invocation_count == deterministic.worker_invocation_count


def test_boot_cli_prints_validated_status_and_artifact_paths(tmp_path: Path) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [
            sys.executable,
            str(repository_root / "scripts" / "run_research_microkernel_boot.py"),
            "--output-root",
            str(tmp_path),
        ],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "status=completed_validated" in result.stdout
    assert "simulation_only=true" in result.stdout
    for name in (
        "microkernel-boot-manifest.json",
        "microkernel-process-tree.json",
        "microkernel-timeline.jsonl",
        "microkernel-boot-report.md",
    ):
        assert f"artifact={tmp_path / name}" in result.stdout
