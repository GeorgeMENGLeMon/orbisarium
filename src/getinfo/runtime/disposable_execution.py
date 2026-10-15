"""Operator-only execution of an explicitly approved test batch; never an AI tool."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

from filelock import FileLock

from getinfo.runtime.disposable_review import review_file, validate_replays

ROOTS = dict(zip((f"T{i}" for i in range(1, 7)), (
    "output/application-foundation-final-pytest", "output/pytest-research-regression-oct08",
    "output/pytest-cpa-checkpoint-oct08", "output/pytest-cpa-sse-final-oct08",
    "output/pytest-cpa-sse-green-oct08", "output/pytest-research-reads-oct08")))

# Pin this operator command to the actual human reply, not claims in arbitrary JSON.
# A different batch or approval window requires another reviewed human checkpoint.
APPROVAL_ANCHOR = {
    "batchSha256": "329374ec22b8c8a0e2e611f464758427b845bab7438f9c0a02ab3588d8988ae8",
    "policySha256": "fc376bb75721b8b862b80b3f8faba766037927a75cc1393f4d4473134110e8a3",
    "approvedAt": "2026-10-15T15:18:19+00:00", "expiresAt": "2026-10-15T17:18:19+00:00",
    "actionCount": 13051, "allocatedBytes": 2400550912,
    "sourceHash": "0601d9d970775e73f9d806161539cdfd07746437e3bcacbadefbd929954e5f46",
}


def seal(batch):
    return hashlib.sha256(json.dumps({k: v for k, v in batch.items() if k != "batchSha256"},
                                    sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def sha(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def _authorization(batch, approval, policy):
    if batch.get("schema") != "disposable-test-review.v0.1":
        raise ValueError("Unknown disposable review contract")
    for key, value in APPROVAL_ANCHOR.items():
        supplied = hashlib.sha256(approval.get("authorizationSource", "").encode()).hexdigest() if key == "sourceHash" else approval.get(key)
        if supplied != value:
            raise PermissionError("Receipt is not the pinned human approval; no reset or substitute authority")
    if (approval.get("decision") != "approved" or approval.get("approvedBy") != "human_user"
            or approval.get("policy") != "disposable_test_state.v0.1"
            or not approval.get("authorizationSource", "").startswith("direct_user_reply:")):
        raise PermissionError("Direct human policy and exact batch approval required")
    if seal(batch) != batch.get("batchSha256") or approval.get("batchSha256") != batch["batchSha256"]:
        raise ValueError("Approved batch hash mismatch")
    if approval.get("policySha256") != sha(policy):
        raise ValueError("Approved policy changed")
    approved, expires = (datetime.fromisoformat(approval[key]) for key in ("approvedAt", "expiresAt"))
    now = datetime.now(UTC)
    if not approved <= now < expires or not timedelta(0) < expires - approved <= timedelta(hours=2):
        raise PermissionError("Approval expired, future-dated or longer than two hours")
    actions = batch["actions"]
    if (not actions or approval.get("actionCount") != len(actions)
            or approval.get("allocatedBytes") != sum(a["allocatedBytes"] for a in actions)):
        raise ValueError("Approved count/allocation mismatch")
    if len({a["path"] for a in actions}) != len(actions) or len({a["actionId"] for a in actions}) != len(actions):
        raise ValueError("Duplicate paths or action IDs")


def _proofs(batch, packet, sdk):
    for key, root in (("proofs", packet), ("sdkProofs", sdk)):
        for name, expected in batch[key].items():
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts or sha(root / relative) != expected:
                raise ValueError("Replay proof hash mismatch")
    read = lambda root, name: json.loads((root / name).read_text())
    backend, worker = read(packet, "replay-backend-receipt.json"), read(sdk, "replay-sdk-receipt.json")
    if backend["network_models_used"] or worker["provider_calls"]:
        raise ValueError("Deterministic replay required")
    metadata = read(packet, "groups-metadata.json")
    verified = validate_replays(backend, worker, packet / "replay-backend.xml", sdk / "replay-sdk.xml",
                               metadata["test_scopes"], allow_incomplete=True)
    if batch["sourceCommit"] != verified["revision"]:
        raise ValueError("Source revision changed")
    unverified = set(verified["unverifiedScopes"])
    generated = set(backend["test_scopes"]) | set(worker["test_scopes"])
    scopes = {g: {s["scope"] for s in metadata["test_scopes"] if s["group"] == g
                  and (g, s["scope"]) not in unverified and s["scope"] in generated} for g in ROOTS}
    manifest = {item["path"]: item for item in read(packet, "cleanup-manifest.json")["items"]}
    preserved = set(batch["preservedNegativeDatabases"]) | {item["path"] for item in batch["blocked"]}
    return scopes, manifest, preserved


def _no_open_consumers(repo, groups):
    command = shutil.which("lsof")
    if not command:
        raise RuntimeError("Cannot prove no open consumers: lsof unavailable")
    roots = [repo / ROOTS[g] for g in groups]
    for root in roots:
        info = root.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Owner-only test roots required; cross-user access cannot be excluded")
    check = subprocess.run([command, "-nP", "-F", "pcfn"],
                           capture_output=True, text=True, timeout=45)
    if check.returncode not in (0, 1) or check.stderr.strip():
        raise RuntimeError("Open-file inventory incomplete")
    prefixes = [str(root) for root in roots]
    # Keep unrelated personal paths out of receipts/logs.
    matches = [line[1:] for line in check.stdout.splitlines() if line.startswith("n")
               and any(line[1:] == prefix or line[1:].startswith(prefix + "/") for prefix in prefixes)]
    if matches:
        raise PermissionError(f"{len(matches)} open consumers in approved test roots; stop writers first")


@contextmanager
def _parent(repo_fd, path):
    descriptor = os.dup(repo_fd)
    try:
        for part in Path(path).parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _unlink_exact(repo_fd, action):
    with _parent(repo_fd, action["path"]) as parent:
        name = Path(action["path"]).name
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            before = os.fstat(descriptor)
            expected = (action["device"], action["inode"], action["sizeBytes"], action["mtimeNs"], 1)
            identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink)
            if not stat.S_ISREG(before.st_mode) or identity(before) != expected:
                raise ValueError("File identity changed before unlink")
            digest = hashlib.sha256()
            for block in iter(lambda: os.read(descriptor, 1024 * 1024), b""):
                digest.update(block)
            if (digest.hexdigest() != action["sha256"] or identity(os.fstat(descriptor)) != expected
                    or identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != expected):
                raise ValueError("File changed during final unlink guard")
            os.unlink(name, dir_fd=parent)
        finally:
            os.close(descriptor)


def run(repo, batch, approval, policy, packet, sdk, output, *, execute=False):
    repo, output = Path(repo).resolve(), Path(output).absolute()
    _authorization(batch, approval, policy)
    scopes, manifest, preserved = _proofs(batch, packet, sdk)
    actions = batch["actions"]
    for action in actions:
        path = action["path"]
        item = manifest.get(path)
        if not item or path in preserved or item["group"] != action["group"] or action["group"] not in ROOTS:
            raise ValueError("Unapproved, protected or unknown manifest action")
        expected_id = hashlib.sha256((path + "\0" + action["sha256"]).encode()).hexdigest()[:24]
        if action["actionId"] != expected_id:
            raise ValueError("Action ID mismatch")
        fresh = review_file(repo, item, allowed_root=ROOTS[action["group"]], regenerated_scopes=scopes[action["group"]])
        if any(fresh[key] != action[key] for key in fresh):
            raise ValueError("Approved file metadata changed")
    preserved_before = {path: sha(repo / path) for path in sorted(preserved)}
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    result = {"schema": "disposable-test-execution.v0.1", "batchSha256": batch["batchSha256"],
              "execute": execute, "status": "verified_preview", "verifiedFiles": len(actions),
              "deletedFiles": 0, "removedAllocatedBytes": 0, "wholeDirectoriesRemoved": 0,
              "startedAt": datetime.now(UTC).isoformat()}

    def save():
        temporary = output / "receipt.tmp"
        temporary.write_text(json.dumps(result, indent=2) + "\n")
        temporary.chmod(0o600)
        temporary.replace(output / "receipt.private.json")

    save()
    if not execute:
        return result
    with FileLock(str(repo / "output/disposable-execution.lock"), timeout=0):
        _authorization(batch, approval, policy)
        try:
            _no_open_consumers(repo, {action["group"] for action in actions})
        except (OSError, RuntimeError, PermissionError) as exc:
            result.update(status="execution_blocked", error=str(exc))
            save()
            raise
        result["status"] = "executing"
        result["volumeFreeBefore"] = shutil.disk_usage(repo).free
        result["projectAllocatedKiBBefore"] = int(subprocess.check_output(
            ["du", "-sk", str(repo.parent)], text=True).split()[0])
        save()
        repo_fd = os.open(repo, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with (output / "actions.private.jsonl").open("x", encoding="utf-8") as journal:
                (output / "actions.private.jsonl").chmod(0o600)
                for index, action in enumerate(actions):
                    if datetime.now(UTC) >= datetime.fromisoformat(approval["expiresAt"]):
                        raise PermissionError("Approval expired during execution")
                    result["uncertainAction"] = {"actionId": action["actionId"], "path": action["path"]}
                    journal.write(json.dumps({**result["uncertainAction"], "phase": "intent",
                                              "sha256": action["sha256"]}) + "\n")
                    journal.flush()
                    os.fsync(journal.fileno())
                    _unlink_exact(repo_fd, action)
                    result["deletedFiles"] += 1
                    result["removedAllocatedBytes"] += action["allocatedBytes"]
                    journal.write(json.dumps({"actionId": action["actionId"], "path": action["path"],
                                              "phase": "completed", "sha256": action["sha256"], "unlinked": True}) + "\n")
                    journal.flush()
                    os.fsync(journal.fileno())
                    result.pop("uncertainAction")
                os.fsync(journal.fileno())
            if any(sha(repo / path) != value for path, value in preserved_before.items()):
                raise ValueError("A preserved guard changed during execution")
            result.update(status="completed", preservedGuardFiles=len(preserved_before), preservedGuardHashesUnchanged=True)
        except BaseException as exc:
            result.update(status="partial_failure", error=str(exc))
            raise
        finally:
            os.close(repo_fd)
            result["finishedAt"] = datetime.now(UTC).isoformat()
            # Persist outcome first: telemetry must never hide a deletion or error.
            save()
            result["telemetryErrors"] = []
            try:
                result["volumeFreeAfter"] = shutil.disk_usage(repo).free
                result["observedVolumeFreeDelta"] = result["volumeFreeAfter"] - result["volumeFreeBefore"]
            except OSError as exc:
                result["telemetryErrors"].append(str(exc))
            try:
                result["projectAllocatedKiBAfter"] = int(subprocess.check_output(
                    ["du", "-sk", str(repo.parent)], text=True).split()[0])
                result["netProjectAllocatedReductionBytes"] = (
                    result["projectAllocatedKiBBefore"] - result["projectAllocatedKiBAfter"]) * 1024
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                result["telemetryErrors"].append(str(exc))
            finally:
                save()
    return result
