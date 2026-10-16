import hashlib
from pathlib import Path

import pytest

from getinfo.runtime.disposable_review import review_file, validate_replays


def fixture(tmp_path):
    path = Path("output/test-replay/test_case0/data.sqlite")
    full = tmp_path / path
    full.parent.mkdir(parents=True)
    full.write_bytes(b"synthetic fixture")
    item = {"path": str(path), "sha256": hashlib.sha256(full.read_bytes()).hexdigest(),
            "size_bytes": full.stat().st_size, "mtime_ns": full.stat().st_mtime_ns}
    return full, item


def test_review_requires_replay_and_never_grants_execution(tmp_path):
    full, item = fixture(tmp_path)
    with pytest.raises(ValueError, match="regenerated"):
        review_file(tmp_path, item, allowed_root="output/test-replay", regenerated_scopes=set())
    result = review_file(tmp_path, item, allowed_root="output/test-replay", regenerated_scopes={"test_case0"})
    assert result["sha256"] == item["sha256"]
    assert result["allocatedBytes"] == full.stat().st_blocks * 512
    assert result["executionAuthorized"] is False


@pytest.mark.parametrize("kind", ["hash", "symlink", "parent_symlink", "hardlink", "escape", "protected"])
def test_review_rejects_unsafe_or_changed_files(tmp_path, kind):
    full, item = fixture(tmp_path)
    root = "output/test-replay"
    if kind == "hash":
        full.write_bytes(b"changed")
    elif kind == "symlink":
        full.unlink()
        full.symlink_to(tmp_path / "private.sqlite")
    elif kind == "parent_symlink":
        full.unlink()
        full.parent.rmdir()
        full.parent.symlink_to(tmp_path)
    elif kind == "hardlink":
        (tmp_path / "other").hardlink_to(full)
    elif kind == "escape":
        item["path"] = "../data.sqlite"
    else:
        root = "data"
    with pytest.raises((ValueError, FileNotFoundError)):
        review_file(tmp_path, item, allowed_root=root, regenerated_scopes={"test_case0"})


@pytest.mark.parametrize("defect", [None, "revision", "missing_revision", "failed_xml", "count", "missing_node", "incomplete_allowed"])
def test_replay_receipts_must_agree_with_revision_xml_and_exact_test_nodes(tmp_path, defect):
    backend = {"base_sha": "a" * 40, "exit_code": 0, "tests": 1, "skipped": 0}
    sdk = dict(backend)
    xml = tmp_path / "replay.xml"
    xml.write_text('<testsuites><testsuite><testcase classname="tests.test_core" name="test_case"/></testsuite></testsuites>')
    scopes = [{"group": "T1", "scope": "test_case0", "test_candidates": [{"path": "tests/test_core.py", "name": "test_case"}]}]
    if defect == "revision":
        sdk["base_sha"] = "b" * 40
    elif defect == "missing_revision":
        sdk.pop("base_sha")
    elif defect == "failed_xml":
        xml.write_text('<testsuites><testcase classname="tests.test_core" name="test_case"><failure/></testcase></testsuites>')
    elif defect == "count":
        sdk["tests"] = 2
    elif defect in {"missing_node", "incomplete_allowed"}:
        scopes[0]["test_candidates"][0]["name"] = "other_test"
    if defect == "incomplete_allowed":
        result = validate_replays(backend, sdk, xml, xml, scopes, allow_incomplete=True)
        assert result["unverifiedScopes"] == [("T1", "test_case0")]
    elif defect:
        with pytest.raises(ValueError):
            validate_replays(backend, sdk, xml, xml, scopes)
    else:
        assert validate_replays(backend, sdk, xml, xml, scopes)["revision"] == backend["base_sha"]
