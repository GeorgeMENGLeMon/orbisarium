import pytest

from getinfo.discovery.investigations import Investigations
from getinfo.workbench.store import WorkbenchStore


def task(jobs, previous=None):
    job = jobs.enqueue("Audit version and evidence lineage", previous_run_id=previous)
    jobs.store.update_job(job["id"], "running", [])
    return job["id"]


def bind(jobs, run_id, scope="scope-a", native="native-a"):
    jobs.event(run_id, "native_session", {"scopeHash": scope, "version": 1})
    if native:
        jobs.event(run_id, "runtime_event", {"type": "thread", "threadId": native})
        jobs.event(run_id, "runtime_event", {"type": "native_checkpoint", "threadId": native,
                                            "checkpoint": "history-a"})
    jobs.store.update_job(run_id, "success", [])


def test_continue_reuses_only_its_bound_lineage_and_has_a_fresh_audit(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    bind(jobs, parent)
    child = task(jobs, parent)
    choice = select_session(jobs, child, "scope-a")
    assert choice == {"threadId": "native-a", "checkpoint": "history-a",
                      "fromRunId": parent, "reason": "compatible_continuation"}
    assert jobs.audit(child).id == child
    assert jobs.audit(child).calls == []


def test_start_does_not_resume_an_unrelated_native_chat(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    bind(jobs, parent)
    fresh = task(jobs)
    assert select_session(jobs, fresh, "scope-a")["threadId"] is None


def test_unbound_legacy_continue_requires_explicit_fresh_start(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    jobs.event(parent, "runtime_event", {"type": "thread", "threadId": "legacy-unscoped"})
    jobs.store.update_job(parent, "success", [])
    child = task(jobs, parent)
    with pytest.raises(PermissionError, match="unbound"):
        select_session(jobs, child, "scope-a")


def test_uncheckpointed_native_turn_cannot_resume_after_worker_loss(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    jobs.event(parent, "native_session", {"version": 1, "scopeHash": "scope-a"})
    jobs.event(parent, "runtime_event", {"type": "thread", "threadId": "native-a"})
    jobs.store.update_job(parent, "interrupted", [])
    child = task(jobs, parent)
    with pytest.raises(PermissionError, match="checkpoint"):
        select_session(jobs, child, "scope-a")


def test_native_history_digest_detects_other_client_turns_and_rollbacks():
    from getinfo.discovery.codex_runtime import history_checkpoint
    turns = [{"id": "turn-a", "status": "completed"}]
    first = history_checkpoint(turns)
    assert history_checkpoint(turns + [{"id": "turn-b", "status": "completed"}]) != first
    assert history_checkpoint([]) != first
    assert history_checkpoint([{**turns[0], "status": "interrupted"}]) != first
    for invalid in ([{"id": "a", "status": "inProgress"}], turns * 2, turns * 201):
        with pytest.raises(PermissionError):
            history_checkpoint(invalid)


def test_changed_account_workspace_or_permission_scope_cannot_resume(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    bind(jobs, parent)
    child = task(jobs, parent)
    with pytest.raises(PermissionError, match="scope"):
        select_session(jobs, child, "different-scope")


def test_empty_interruption_can_resume_nearest_compatible_ancestor(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    bind(jobs, parent)
    interrupted = task(jobs, parent)
    jobs.store.update_job(interrupted, "interrupted", [])
    child = task(jobs, interrupted)
    assert select_session(jobs, child, "scope-a")["fromRunId"] == parent


def test_stale_parent_cannot_resume_history_advanced_by_a_sibling(tmp_path):
    from getinfo.discovery.sessions import select_session
    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = task(jobs)
    bind(jobs, parent)
    sibling = task(jobs, parent)
    bind(jobs, sibling)
    stale = task(jobs, parent)
    with pytest.raises(PermissionError, match="advanced"):
        select_session(jobs, stale, "scope-a")


def test_scope_includes_identity_dataset_policy_and_tool_schemas(tmp_path):
    from getinfo.discovery.sessions import session_scope
    jobs = Investigations(WorkbenchStore(tmp_path))
    jobs.enqueue("Initialize this controlled workspace")
    inventory = [{"name": "get_investigation_context", "parameters": {"type": "object"}}]
    args = dict(inventory=inventory, instructions="safety instructions", account_scope="account-a")
    original = session_scope(jobs, **args)
    assert session_scope(jobs, **args) == original
    assert session_scope(jobs, **{**args, "account_scope": "account-b"}) != original
    assert session_scope(jobs, **{**args, "instructions": "changed policy"}) != original
    assert session_scope(jobs, **{**args, "inventory": []}) != original
    other = Investigations(WorkbenchStore(tmp_path / "other"))
    other.enqueue("Initialize another controlled workspace")
    assert session_scope(other, **args) != original
    with jobs.research.application() as app:
        app.journal.append("discovery_seed", "audited_export", {"sha256": "new-dataset"})
    assert session_scope(jobs, **args) != original
    with pytest.raises(PermissionError):
        session_scope(jobs, **{**args, "account_scope": None})


def test_runtime_refuses_archived_active_or_unknown_threads_without_unarchiving():
    from getinfo.discovery.codex_runtime import check_resumable_thread
    good = {"id": "native-a", "path": "/local/.codex/sessions/session.jsonl",
            "modelProvider": "openai", "status": {"type": "notLoaded"}, "ephemeral": False}
    check_resumable_thread(good, "native-a")
    for changed in ({"path": "/local/.codex/archived_sessions/session.jsonl"},
                    {"path": None}, {"status": {"type": "active"}}, {"id": "wrong"},
                    {"modelProvider": "other"}, {"ephemeral": True}):
        with pytest.raises(PermissionError):
            check_resumable_thread({**good, **changed}, "native-a")


def test_runtime_requires_actual_mcp_context_bound_to_the_new_run():
    from getinfo.discovery.codex_runtime import check_run_binding
    import json
    good = {"content": [{"type": "text", "text": json.dumps({"result": {"runId": "new-run"}})}]}
    check_run_binding(good, "new-run")
    for changed in ({"isError": True}, {"content": []}, {"content": [{"type": "text", "text": "broken"}]}):
        with pytest.raises(PermissionError):
            check_run_binding({**good, **changed}, "new-run")
    with pytest.raises(PermissionError):
        check_run_binding(good, "old-run")


def test_runtime_rejects_external_history_change_before_resuming_or_model_execution(tmp_path):
    pytest.importorskip("openai_codex")
    from types import SimpleNamespace
    from getinfo.discovery.codex_runtime import ControlledCodex

    class Stored:
        def model_dump(self, **kwargs):
            return {"id": "native-a", "path": "/local/.codex/sessions/a.jsonl",
                    "modelProvider": "openai", "status": {"type": "notLoaded"}, "ephemeral": False}

    class Client:
        def thread_read(self, native_id):
            return SimpleNamespace(thread=Stored())

        def thread_resume(self, *args):
            pytest.fail("Changed native history must never be resumed")

    runtime = ControlledCodex.__new__(ControlledCodex)
    runtime.client, runtime.root, runtime.expected_mcp = Client(), tmp_path, {}
    runtime.history_checkpoint = lambda native_id: "externally-advanced-history"
    with pytest.raises(PermissionError, match="history changed"):
        runtime.run("Continue", instructions="No writes", thread_id="native-a",
                    expected_checkpoint="owned-checkpoint")


def test_runtime_rechecks_history_loaded_by_resume_before_starting_a_turn(tmp_path):
    pytest.importorskip("openai_codex")
    from types import SimpleNamespace
    from getinfo.discovery.codex_runtime import ControlledCodex
    current = ["owned-checkpoint"]

    class Stored:
        def model_dump(self, **kwargs):
            return {"id": "native-a", "path": "/local/.codex/sessions/a.jsonl",
                    "modelProvider": "openai", "status": {"type": "notLoaded"}, "ephemeral": False}

    class Acknowledgement:
        thread = SimpleNamespace(id="native-a")

        def model_dump(self, **kwargs):
            return {"model": "gpt-6.1-sol", "modelProvider": "openai", "approvalPolicy": "never",
                    "sandbox": {"type": "readOnly"}}

    class Client:
        def thread_read(self, native_id):
            return SimpleNamespace(thread=Stored())

        def thread_resume(self, *args):
            current[0] = "foreign-turn-loaded-during-resume"
            return Acknowledgement()

    runtime = ControlledCodex.__new__(ControlledCodex)
    runtime.client, runtime.root, runtime.expected_mcp = Client(), tmp_path, {}
    runtime.history_checkpoint = lambda native_id: current[0]
    with pytest.raises(PermissionError, match="history changed"):
        runtime.run("Continue", instructions="No writes", thread_id="native-a",
                    expected_checkpoint="owned-checkpoint")
