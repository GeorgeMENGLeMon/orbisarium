import sys
import threading
import time

import pytest

from getinfo.workbench.store import WorkbenchStore


def test_unhandled_research_job_never_falls_through_to_refresh(tmp_path):
    from getinfo.workbench.jobs import JobRunner

    store = WorkbenchStore(tmp_path)
    task = store.enqueue("investigation", {"question": "Memory"})
    def unavailable(source):
        raise TimeoutError("No network in test")
    assert JobRunner(store, refresh=unavailable).run_once()
    assert store.job(task["id"])["status"] == "failed"
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM wb_source_health").fetchone()[0] == 0


def test_worker_exit_without_verified_completion_is_not_success(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.discovery.runner import InvestigationRunner

    jobs = Investigations(WorkbenchStore(tmp_path))
    task = jobs.enqueue("Investigate Agent Memory")
    runner = InvestigationRunner(jobs.store, worker_command=(sys.executable, "-c", "pass"), timeout=2)
    status, _ = runner(task)
    assert status == "failed"
    assert jobs.get(task["id"])["status"] == "failed"


def test_rejected_continuation_reports_the_existing_fresh_start_action(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.discovery.runner import InvestigationRunner

    jobs = Investigations(WorkbenchStore(tmp_path))
    task = jobs.enqueue("Continue a prior version audit")
    jobs.event(task["id"], "worker_error", {"type": "PermissionError", "code": "native_continuation_rejected"})
    status, results = InvestigationRunner(jobs.store, worker_command=(sys.executable, "-c", "pass"))(task)
    assert status == "failed"
    assert "Start a fresh investigation" in results[0]["error"]
    assert "previous results remain saved" in results[0]["error"]


def test_deadline_interrupts_real_child_process_without_canonical_changes(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.discovery.runner import InvestigationRunner

    jobs = Investigations(WorkbenchStore(tmp_path))
    task = jobs.enqueue("Investigate Agent Memory")
    runner = InvestigationRunner(jobs.store, worker_command=(sys.executable, "-c", "import time; time.sleep(30)"), timeout=0.2)
    start = time.monotonic()
    status, _ = runner(task, threading.Event())
    assert status == "interrupted"
    assert time.monotonic()-start < 5
    with jobs.research.application() as app:
        assert app.canonical_state()["assertion"] == []


def test_cancel_before_start_does_not_launch_a_worker(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.discovery.runner import InvestigationRunner

    jobs = Investigations(WorkbenchStore(tmp_path))
    task = jobs.enqueue("Investigate Agent Memory")
    jobs.cancel(task["id"])
    status, _ = InvestigationRunner(jobs.store, worker_command=("/does/not/exist",))(task)
    assert status == "interrupted"


@pytest.mark.parametrize("denied_signal", [0, 15])
def test_transient_macos_group_permission_error_still_waits_for_owned_exit(monkeypatch, denied_signal):
    import os
    import signal
    import subprocess
    from getinfo.discovery.runner import _terminate

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
    original = os.killpg
    denied = False

    def transient(group, sig):
        nonlocal denied
        if group == process.pid and sig == denied_signal and not denied:
            denied = True
            raise PermissionError(1, "Transient Darwin group-exit race")
        return original(group, sig)

    monkeypatch.setattr(os, "killpg", transient)
    try:
        _terminate(process)
        assert process.returncode in {-signal.SIGTERM, -signal.SIGKILL}
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)


def test_persistent_group_permission_denial_never_claims_success(monkeypatch):
    import os
    import subprocess
    from getinfo.discovery.runner import _terminate

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
    original = os.killpg

    def denied(group, sig):
        if group == process.pid:
            raise PermissionError(1, "Persistent denial")
        return original(group, sig)

    monkeypatch.setattr(os, "killpg", denied)
    try:
        with pytest.raises(PermissionError):
            _terminate(process)
        assert process.poll() is None
    finally:
        process.kill()
        process.wait(timeout=3)


def test_termination_kills_a_same_group_child_after_leader_exits(tmp_path):
    import os
    import signal
    import subprocess
    from getinfo.discovery.runner import _terminate

    pid_file = tmp_path / "child.pid"
    child = "import os,signal,time; from pathlib import Path; signal.signal(signal.SIGTERM,signal.SIG_IGN); Path("+repr(str(pid_file))+").write_text(str(os.getpid())); time.sleep(30)"
    leader = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',"+repr(child)+"]); time.sleep(30)"], start_new_session=True)
    try:
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid_file.exists()
        child_pid = int(pid_file.read_text())
        _terminate(leader)
        state = subprocess.run(["ps", "-p", str(child_pid), "-o", "stat="], capture_output=True, text=True).stdout.strip()
        assert not state or state.startswith("Z")
    finally:
        try:
            os.killpg(leader.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        leader.wait(timeout=3)
