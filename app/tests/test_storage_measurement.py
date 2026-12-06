from pathlib import Path

import pytest

from getinfo.runtime.storage_measurement import measure_roots


def test_measurement_never_reads_content_or_follows_symlinks(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "article.md").write_text("public article")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "not-in-scope.md").write_text("outside")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    for name in ("secrets", "browser-profiles"):
        protected = root / name
        protected.mkdir()
        (protected / "do-not-enumerate").write_text("private")
    (root / "auth.json").write_text("private auth")

    def forbidden(*args, **kwargs):
        raise AssertionError("measurement must not open file contents")

    monkeypatch.setattr(Path, "open", forbidden)
    result = measure_roots({"project": root})
    assert result["mode"] == "measurement_only"
    assert result["deletion_authorized"] is False
    assert result["content_reads"] == 0
    assert result["summary"]["symlink_count"] == 1
    assert result["summary"]["opaque_directory_count"] == 2
    assert all("not-in-scope" not in item["path"] for item in result["files"])
    assert all("do-not-enumerate" not in item["path"] for item in result["files"])
    assert all("auth.json" not in item["path"] for item in result["files"])
    assert next(x for x in result["files"] if x["path"].endswith("article.md"))["logical_bytes"] == 14


def test_hardlinks_are_not_counted_as_exclusive_reclaimable_blocks(tmp_path):
    import os

    a = tmp_path / "a.md"
    a.write_text("same inode")
    os.link(a, tmp_path / "b.md")
    result = measure_roots({"project": tmp_path})
    assert result["summary"]["regular_file_count"] == 2
    assert result["summary"]["distinct_inode_count"] == 1
    assert result["summary"]["allocated_bytes"] == a.stat().st_blocks * 512
    assert result["summary"]["logical_bytes"] == 20
    assert all("sha256" not in item for item in result["files"])


def test_missing_root_is_a_reported_gap(tmp_path):
    result = measure_roots({"missing": tmp_path / "missing"})
    assert result["status"] == "completed_with_gaps"
    assert result["errors"][0]["reason"] == "missing_root"


def test_symlink_ancestor_is_rejected_without_traversal(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "child").mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        measure_roots({"project": alias / "child"})


def test_overlapping_roots_are_rejected(tmp_path):
    (tmp_path / "child").mkdir()
    with pytest.raises(ValueError, match="overlap"):
        measure_roots({"a": tmp_path, "b": tmp_path / "child"})


def test_root_replaced_after_validation_cannot_escape_scope(tmp_path, monkeypatch):
    import os

    root = tmp_path / "project"
    root.mkdir()
    (root / "inside.md").write_text("inside")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "outside-only.md").write_text("outside")
    original = os.walk
    original_fwalk = os.fwalk
    swapped = False

    def swap():
        nonlocal swapped
        if not swapped:
            root.rename(tmp_path / "old-project")
            root.symlink_to(outside, target_is_directory=True)
            swapped = True

    def swap_then_walk(*args, **kwargs):
        swap()
        yield from original(*args, **kwargs)

    def swap_then_fwalk(*args, **kwargs):
        swap()
        yield from original_fwalk(*args, **kwargs)

    monkeypatch.setattr(os, "walk", swap_then_walk)
    monkeypatch.setattr(os, "fwalk", swap_then_fwalk)
    result = measure_roots({"project": root})
    assert swapped is True
    assert not any("outside-only" in item["path"] for item in result["files"])
    assert result["status"] == "completed_with_gaps"


def test_parent_components_cannot_hide_symlink_ancestors(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="parent|symlink"):
        measure_roots({"project": alias / ".." / "outside"})
