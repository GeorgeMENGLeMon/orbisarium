from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
import subprocess

import pytest


def prepare(tmp_path, monkeypatch):
    from getinfo.runtime.disposable_execution import seal
    from getinfo.runtime.disposable_review import review_file
    repo = tmp_path / "repo"
    root = "output/application-foundation-final-pytest"
    entries, actions = [], []
    for name in ("a.sqlite", "b.json"):
        path = repo / root / "test_case0" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test-only generated material")
        (repo / root).chmod(0o700)
        item = {"path": str(path.relative_to(repo)), "group": "T1", "retention_class": "runtime_state",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size_bytes": path.stat().st_size,
                "mtime_ns": path.stat().st_mtime_ns}
        entries.append(item)
        action = review_file(repo, item, allowed_root=root, regenerated_scopes={"test_case0"})
        action.update(group="T1", actionId=hashlib.sha256((item["path"] + "\0" + item["sha256"]).encode()).hexdigest()[:24])
        actions.append(action)
    packet, sdk = tmp_path / "proof", tmp_path / "sdk"
    packet.mkdir()
    sdk.mkdir()
    dump = lambda p, value: p.write_text(json.dumps(value))
    dump(packet / "cleanup-manifest.json", {"items": entries})
    dump(packet / "groups-metadata.json", {"test_scopes": [{"group": "T1", "scope": "test_case0",
        "test_candidates": [{"path": "tests/test_case.py", "name": "test_case"}]}]})
    for path in (packet / "replay-backend-receipt.json", sdk / "replay-sdk-receipt.json"):
        dump(path, {"base_sha": "a" * 40, "exit_code": 0, "tests": 1, "skipped": 0,
                    "test_scopes": ["test_case0"], "network_models_used": False, "provider_calls": 0})
    xml = '<testsuites><testcase classname="tests.test_case" name="test_case"/></testsuites>'
    (packet / "replay-backend.xml").write_text(xml)
    (sdk / "replay-sdk.xml").write_text(xml)
    dump(packet / "negative.json", [])
    batch = {"schema": "disposable-test-review.v0.1", "actions": actions, "blocked": [],
             "preservedNegativeDatabases": [], "sourceCommit": "a" * 40,
             "proofs": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in packet.iterdir()},
             "sdkProofs": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sdk.iterdir()}}
    batch["batchSha256"] = seal(batch)
    policy = tmp_path / "policy.md"
    policy.write_text("Explicitly approved disposable test exception; unique state excluded")
    now = datetime.now(UTC)
    approval = {"decision": "approved", "approvedBy": "human_user", "policy": "disposable_test_state.v0.1",
                "batchSha256": batch["batchSha256"], "policySha256": hashlib.sha256(policy.read_bytes()).hexdigest(),
                "approvedAt": now.isoformat(), "expiresAt": (now + timedelta(hours=1)).isoformat(),
                "authorizationSource": "direct_user_reply:test", "actionCount": len(actions),
                "allocatedBytes": sum(a["allocatedBytes"] for a in actions)}
    from getinfo.runtime import disposable_execution as executor
    monkeypatch.setattr(executor, "APPROVAL_ANCHOR", {
        **{key: approval[key] for key in ("batchSha256", "policySha256", "approvedAt", "expiresAt", "actionCount", "allocatedBytes")},
        "sourceHash": hashlib.sha256(approval["authorizationSource"].encode()).hexdigest()}, raising=False)
    kept = repo / root / "test_case0" / "held.txt"
    kept.write_text("unapproved; keep")
    return repo, packet, sdk, policy, batch, approval, kept


def test_disposal_preview_never_deletes_and_execute_removes_only_exact_files(tmp_path, monkeypatch):
    from getinfo.runtime.disposable_execution import run
    repo, packet, sdk, policy, batch, approval, kept = prepare(tmp_path, monkeypatch)
    preview = run(repo, batch, approval, policy, packet, sdk, tmp_path / "preview", execute=False)
    assert preview["deletedFiles"] == 0
    assert all((repo / a["path"]).is_file() for a in batch["actions"])
    result = run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    assert result["deletedFiles"] == 2
    assert result["removedAllocatedBytes"] == approval["allocatedBytes"]
    assert all(not (repo / a["path"]).exists() for a in batch["actions"])
    assert kept.read_text() == "unapproved; keep"
    assert kept.parent.is_dir()


@pytest.mark.parametrize("defect", ["approval", "expired", "reset_window", "source", "long_window", "policy", "batch", "proof", "changed_last", "inode", "symlink", "protected", "duplicate"])
def test_disposal_rejects_entire_batch_before_any_unlink(tmp_path, monkeypatch, defect):
    from getinfo.runtime.disposable_execution import run, seal
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    first = repo / batch["actions"][0]["path"]
    last = repo / batch["actions"][-1]["path"]
    if defect == "approval":
        approval["decision"] = "not_approved"
    elif defect == "expired":
        approval["expiresAt"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    elif defect == "reset_window":
        approval["approvedAt"] = datetime.now(UTC).isoformat()
        approval["expiresAt"] = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    elif defect == "source":
        approval["authorizationSource"] = "direct_user_reply:invented"
    elif defect == "long_window":
        approval["expiresAt"] = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    elif defect == "policy":
        policy.write_text("different policy")
    elif defect == "batch":
        batch["actions"][0]["sha256"] = "0" * 64
    elif defect == "proof":
        (packet / "replay-backend.xml").write_text("changed proof")
    elif defect == "changed_last":
        last.write_bytes(b"new meaningful data; must retain")
    elif defect == "inode":
        batch["actions"][-1]["inode"] += 1
    elif defect == "symlink":
        last.unlink()
        last.symlink_to(first)
    elif defect == "protected":
        batch["actions"][-1]["path"] = "data/runtime.sqlite"
    elif defect == "duplicate":
        batch["actions"].append(dict(batch["actions"][0]))
    if defect in {"inode", "protected", "duplicate"}:
        batch["batchSha256"] = seal(batch)
        approval["batchSha256"] = batch["batchSha256"]
        from getinfo.runtime import disposable_execution as executor
        monkeypatch.setitem(executor.APPROVAL_ANCHOR, "batchSha256", batch["batchSha256"])
    with pytest.raises((ValueError, OSError, PermissionError)):
        run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    assert first.is_file()


def test_mid_execution_io_failure_is_partial_not_passed_or_silently_retried(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, packet, sdk, policy, batch, approval, kept = prepare(tmp_path, monkeypatch)
    original = executor._unlink_exact
    calls = 0

    def fail_on_second(repo_fd, action):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected disk error")
        return original(repo_fd, action)

    monkeypatch.setattr(executor, "_unlink_exact", fail_on_second)
    with pytest.raises(OSError, match="disk error"):
        executor.run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    receipt = json.loads((tmp_path / "execute/receipt.private.json").read_text())
    assert receipt["status"] == "partial_failure" and receipt["deletedFiles"] == 1
    assert (repo / batch["actions"][1]["path"]).is_file() and kept.is_file()


def test_live_open_consumer_blocks_execution_before_deleting(tmp_path, monkeypatch):
    from getinfo.runtime.disposable_execution import run
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    first = repo / batch["actions"][0]["path"]
    with first.open("rb"):
        with pytest.raises(PermissionError, match="open consumers"):
            run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    assert first.is_file()


def test_exact_root_directory_descriptor_blocks_execution(tmp_path, monkeypatch):
    from getinfo.runtime.disposable_execution import run, ROOTS
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    descriptor = os.open(repo / ROOTS["T1"], os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(PermissionError, match="open consumers"):
            run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    finally:
        os.close(descriptor)
    assert (repo / batch["actions"][0]["path"]).is_file()


def test_intent_is_durable_before_unlink_and_interrupt_is_reconcilable(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    output = tmp_path / "execute"

    def interrupt(repo_fd, action):
        lines = [json.loads(line) for line in (output / "actions.private.jsonl").read_text().splitlines()]
        assert lines[-1]["phase"] == "intent" and lines[-1]["actionId"] == action["actionId"]
        raise KeyboardInterrupt("simulated interruption")

    monkeypatch.setattr(executor, "_unlink_exact", interrupt)
    with pytest.raises(KeyboardInterrupt):
        executor.run(repo, batch, approval, policy, packet, sdk, output, execute=True)
    receipt = json.loads((output / "receipt.private.json").read_text())
    assert receipt["uncertainAction"]["actionId"] == batch["actions"][0]["actionId"]
    assert receipt["status"] == "partial_failure"


def test_telemetry_failure_cannot_suppress_completed_receipt(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    check = executor.subprocess.check_output
    calls = 0

    def fail_second_measurement(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise subprocess.CalledProcessError(1, args[0])
        return check(*args, **kwargs)

    monkeypatch.setattr(executor.subprocess, "check_output", fail_second_measurement)
    result = executor.run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
    assert result["status"] == "completed" and result["deletedFiles"] == 2
    receipt = json.loads((tmp_path / "execute/receipt.private.json").read_text())
    assert receipt["status"] == "completed" and receipt["telemetryErrors"]


def test_explicit_resume_keeps_original_batch_and_restores_frozen_parent_permissions(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, packet, sdk, policy, batch, approval, kept = prepare(tmp_path, monkeypatch)
    original = executor._unlink_exact
    calls = 0

    def fail_second(repo_fd, action):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated interrupted batch")
        return original(repo_fd, action)

    monkeypatch.setattr(executor, "_unlink_exact", fail_second)
    previous = tmp_path / "first"
    with pytest.raises(OSError):
        executor.run(repo, batch, approval, policy, packet, sdk, previous, execute=True)
    monkeypatch.setattr(executor, "_unlink_exact", original)
    kept.parent.chmod(0o550)
    try:
        result = executor.run(repo, batch, approval, policy, packet, sdk, tmp_path / "resume", execute=True,
                              resume_from=previous, allow_owner_write=True)
        assert result["deletedFiles"] == 2 and result["newlyDeletedFiles"] == 1
        assert result["removedAllocatedBytes"] == approval["allocatedBytes"]
        assert result["batchSha256"] == batch["batchSha256"]
        assert kept.is_file() and kept.parent.stat().st_mode & 0o777 == 0o550
        assert len(result["temporaryWritableParents"]) == 1
    finally:
        kept.parent.chmod(0o700)


def test_frozen_parent_requires_explicit_flag_before_any_unlink(tmp_path, monkeypatch):
    from getinfo.runtime.disposable_execution import run
    repo, packet, sdk, policy, batch, approval, kept = prepare(tmp_path, monkeypatch)
    kept.parent.chmod(0o550)
    try:
        with pytest.raises(PermissionError, match="read-only"):
            run(repo, batch, approval, policy, packet, sdk, tmp_path / "execute", execute=True)
        assert all((repo / action["path"]).is_file() for action in batch["actions"])
    finally:
        kept.parent.chmod(0o700)


def test_resume_rejects_forged_prior_journal(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, packet, sdk, policy, batch, approval, _ = prepare(tmp_path, monkeypatch)
    previous = tmp_path / "first"
    original = executor._unlink_exact
    monkeypatch.setattr(executor, "_unlink_exact", lambda *args: (_ for _ in ()).throw(OSError("interrupted")))
    with pytest.raises(OSError):
        executor.run(repo, batch, approval, policy, packet, sdk, previous, execute=True)
    monkeypatch.setattr(executor, "_unlink_exact", original)
    (previous / "actions.private.jsonl").write_text(json.dumps({"phase": "completed", "actionId": "invented"}) + "\n")
    with pytest.raises(ValueError, match="journal"):
        executor.run(repo, batch, approval, policy, packet, sdk, tmp_path / "resume", execute=True, resume_from=previous)
    assert all((repo / action["path"]).is_file() for action in batch["actions"])


def test_expired_approval_cannot_enable_frozen_parent_write_access(tmp_path, monkeypatch):
    from getinfo.runtime import disposable_execution as executor
    repo, _, _, _, batch, _, kept = prepare(tmp_path, monkeypatch)
    kept.parent.chmod(0o550)
    info = kept.parent.stat()
    parents = {str(kept.parent.relative_to(repo)): {"mode": 0o550, "device": info.st_dev, "inode": info.st_ino}}
    descriptor = os.open(repo, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(PermissionError, match="expired"):
            with executor._temporary_owner_write(descriptor, parents, lambda event: None,
                                                 datetime.now(UTC) - timedelta(seconds=1)):
                pytest.fail("expired approval enabled parent write")
        assert kept.parent.stat().st_mode & 0o777 == 0o550
    finally:
        os.close(descriptor)
        kept.parent.chmod(0o700)
