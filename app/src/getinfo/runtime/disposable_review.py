"""Read-only evidence for a proposed test-artifact exception, never deletion authority."""
from __future__ import annotations

import hashlib
from pathlib import Path
import stat
import xml.etree.ElementTree as ET


def validate_replays(backend: dict, sdk: dict, backend_xml: Path, sdk_xml: Path, scopes: list[dict], *, allow_incomplete=False):
    revision = backend.get("base_sha")
    if not revision or sdk.get("base_sha") != revision:
        raise ValueError("Replay source revisions are missing or inconsistent")
    passed = set()
    for receipt, xml in ((backend, backend_xml), (sdk, sdk_xml)):
        cases = list(ET.parse(xml).getroot().iter("testcase"))
        failed = [case for case in cases if case.find("failure") is not None or case.find("error") is not None]
        skipped = [case for case in cases if case.find("skipped") is not None]
        if receipt.get("exit_code") != 0 or failed or len(cases) != receipt.get("tests"):
            raise ValueError("Replay XML and successful receipt disagree")
        count = receipt.get("skipped", 0)
        if (len(count) if isinstance(count, list) else count) != len(skipped):
            raise ValueError("Replay skip counts disagree")
        for case in cases:
            if case not in skipped:
                passed.add((case.get("classname", ""), case.get("name", "").split("[")[0]))
    unverified = []
    for scope in scopes:
        candidates = scope.get("test_candidates", [])
        if not any((str(Path(c["path"]).with_suffix("")).replace("/", "."), c["name"]) in passed for c in candidates):
            unverified.append((scope["group"], scope["scope"]))
    if unverified and not allow_incomplete:
        raise ValueError(f"No successful exact test node covers {unverified[0]}")
    return {"revision": revision, "unverifiedScopes": unverified}


def review_file(repo: Path, item: dict, *, allowed_root: str, regenerated_scopes: set[str]) -> dict:
    root, relative = Path(allowed_root), Path(item["path"])
    if root.is_absolute() or len(root.parts) != 2 or root.parts[0] != "output":
        raise ValueError("Only an explicit output test root can be reviewed")
    if relative.is_absolute() or ".." in relative.parts or not relative.is_relative_to(root):
        raise ValueError("File outside exact test root")
    rest = relative.relative_to(root)
    if len(rest.parts) < 2 or rest.parts[0] not in regenerated_scopes:
        raise ValueError("Test scope has not been independently regenerated")
    cursor = repo
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError("Links are not disposable review candidates")
    before = cursor.stat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("Only unshared regular files can be reviewed")
    digest = hashlib.sha256()
    with cursor.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    after = cursor.stat()
    identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_nlink)
    if identity(before) != identity(after) or digest.hexdigest() != item["sha256"]:
        raise ValueError("File changed since reviewed manifest")
    if before.st_size != item["size_bytes"] or before.st_mtime_ns != item["mtime_ns"]:
        raise ValueError("File metadata changed since reviewed manifest")
    return {"path": relative.as_posix(), "sha256": digest.hexdigest(),
            "sizeBytes": before.st_size, "allocatedBytes": before.st_blocks * 512,
            "device": before.st_dev, "inode": before.st_ino, "mtimeNs": before.st_mtime_ns,
            "regeneratedScope": rest.parts[0], "executionAuthorized": False}
