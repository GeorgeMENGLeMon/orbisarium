import pytest

from getinfo.discovery.investigations import Investigations, InvestigationTools
from getinfo.discovery.sessions import session_scope
from getinfo.workbench.store import WorkbenchStore


def test_worker_passes_verified_ancestor_and_new_run_binding_to_runtime(tmp_path, monkeypatch):
    from getinfo.discovery import worker

    jobs = Investigations(WorkbenchStore(tmp_path))
    parent = jobs.enqueue("Inspect ReAct using retained evidence")
    inventory = InvestigationTools(jobs, parent["id"]).inventory()
    scope = session_scope(jobs, inventory=inventory, instructions=worker.INSTRUCTIONS, account_scope="account-a")
    jobs.event(parent["id"], "native_session", {"version": 1, "scopeHash": scope})
    jobs.event(parent["id"], "runtime_event", {"type": "thread", "threadId": "native-a"})
    jobs.event(parent["id"], "runtime_event", {"type": "native_checkpoint", "threadId": "native-a",
                                              "checkpoint": "history-a"})
    jobs.store.update_job(parent["id"], "success", [])
    child = jobs.enqueue("Continue checking exact version provenance", previous_run_id=parent["id"])
    jobs.store.update_job(child["id"], "running", [])

    class StopBeforeModel(Exception):
        pass

    class Runtime:
        account_scope = "account-a"

        def __init__(self, execution, *, mcp):
            assert mcp["getinformation"]["args"][-1] == child["id"]
            assert str(tmp_path) in mcp["getinformation"]["args"]

        def run(self, prompt, **kwargs):
            assert kwargs["thread_id"] == "native-a"
            assert kwargs["expected_checkpoint"] == "history-a"
            assert kwargs["expected_run_id"] == child["id"]
            assert not kwargs["cancel"]()
            raise StopBeforeModel()

        def close(self):
            pass

    monkeypatch.setattr(worker, "ControlledCodex", Runtime)
    with pytest.raises(StopBeforeModel):
        worker.run_one(tmp_path, child["id"])
    binding = next(e["value"] for e in jobs.events(child["id"]) if e["type"] == "native_session")
    assert binding["fromRunId"] == parent["id"]
    assert binding["reason"] == "compatible_continuation"
    assert jobs.audit(child["id"]).calls == []
