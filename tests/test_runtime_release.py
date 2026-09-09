from __future__ import annotations

import hashlib
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from getinfo.runtime.release import (
    activate_runtime_release,
    archive_runtime_release,
    build_runtime_release,
    verify_runtime_release,
)


def test_runtime_release_is_minimal_manifested_and_secret_free(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src/getinfo").mkdir(parents=True)
    (repo / "config/prompts").mkdir(parents=True)
    (repo / "contracts").mkdir()
    (repo / "docs/ui-previews-v2").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "systemd").mkdir()
    (repo / "tests").mkdir()
    (repo / "output").mkdir()
    (repo / "secrets").mkdir()
    (repo / "src/getinfo/runtime.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "config/prompts/research.txt").write_text("research\n", encoding="utf-8")
    (repo / "contracts/daily.yaml").write_text("id: daily\n", encoding="utf-8")
    (repo / "docs/ui-previews-v2/index.html").write_text("<main>Dashboard</main>\n", encoding="utf-8")
    (repo / "scripts/run.py").write_text("print('run')\n", encoding="utf-8")
    (repo / "systemd/getinfo.service").write_text("[Service]\n", encoding="utf-8")
    (repo / "tests/test_unused.py").write_text("assert True\n", encoding="utf-8")
    (repo / "output/private.md").write_text("private\n", encoding="utf-8")
    (repo / "secrets/key").write_text("secret\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[project]\nname='getinfo'\n", encoding="utf-8")

    release = tmp_path / "release"
    result = build_runtime_release(repo, release, release_id="coverage-20260809")
    manifest = json.loads((release / "release-manifest.json").read_text(encoding="utf-8"))

    assert result["status"] == "pass"
    assert manifest["releaseId"] == "coverage-20260809"
    assert "src/getinfo/runtime.py" in manifest["files"]
    assert "config/prompts/research.txt" in manifest["files"]
    assert "contracts/daily.yaml" in manifest["files"]
    assert "docs/ui-previews-v2/index.html" in manifest["files"]
    assert "pyproject.toml" in manifest["files"]
    assert "tests/test_unused.py" not in manifest["files"]
    assert "output/private.md" not in manifest["files"]
    assert "secrets/key" not in manifest["files"]
    assert not (release / "tests").exists()
    assert not (release / "output").exists()
    assert not (release / "secrets").exists()
    for relative, record in manifest["files"].items():
        content = (release / relative).read_bytes()
        assert record["sha256"] == hashlib.sha256(content).hexdigest()
        assert record["sizeBytes"] == len(content)


def test_runtime_release_refuses_to_overwrite_existing_directory(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("pass\n", encoding="utf-8")
    release = tmp_path / "release"
    release.mkdir()

    try:
        build_runtime_release(repo, release, release_id="duplicate")
    except FileExistsError:
        pass
    else:
        raise AssertionError("existing release directory must not be overwritten")


def test_runtime_release_materializes_immutable_source_commit(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("pass\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=GetInformation Test", "-c", "user.email=test@example.com", "add", "."],
        cwd=repo,
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=GetInformation Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "fixture",
        ],
        cwd=repo,
        check=True,
    )
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    release = tmp_path / "release"
    build_runtime_release(repo, release, release_id="commit-bound")
    manifest = json.loads(
        (release / "release-manifest.json").read_text(encoding="utf-8")
    )

    assert (release / "RELEASE_COMMIT").read_text(encoding="utf-8") == f"{commit}\n"
    assert "RELEASE_COMMIT" in manifest["files"]
    assert manifest["sourceCommit"] == commit


def test_runtime_release_archive_has_no_appledouble_or_undeclared_members(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("pass\n", encoding="utf-8")
    release = tmp_path / "release-id"
    build_runtime_release(repo, release, release_id="release-id")
    archive = tmp_path / "release-id.tar.gz"

    result = archive_runtime_release(release, archive)

    assert result["status"] == "pass"
    with tarfile.open(archive, "r:gz") as handle:
        members = [member.name for member in handle.getmembers() if member.isfile()]
    assert members == [
        "release-id/release-manifest.json",
        "release-id/RELEASE_COMMIT",
        "release-id/src/app.py",
    ]
    assert not any(Path(name).name.startswith("._") for name in members)


def test_runtime_release_verifier_rejects_unmanifested_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("pass\n", encoding="utf-8")
    release = tmp_path / "release"
    build_runtime_release(repo, release, release_id="release")

    (release / "src/__pycache__").mkdir()
    (release / "src/__pycache__/app.cpython-312.pyc").write_bytes(b"generated")
    assert verify_runtime_release(release)["status"] == "pass"
    (release / "src/._app.py").write_bytes(b"\x00\x01")

    with pytest.raises(ValueError, match="undeclared"):
        verify_runtime_release(release)


def test_runtime_release_activation_wires_shared_venv_and_switches_atomically(tmp_path: Path) -> None:
    repo = tmp_path / "repo-source"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("pass\n", encoding="utf-8")
    release = tmp_path / "releases" / "release-id"
    build_runtime_release(repo, release, release_id="release-id")
    shared_venv = tmp_path / "shared" / "venv"
    (shared_venv / "bin").mkdir(parents=True)
    python = shared_venv / "bin/python"
    python.write_text("#!/bin/sh\n", encoding="utf-8")
    python.chmod(0o755)
    runtime_link = tmp_path / "runtime" / "repo"

    result = activate_runtime_release(
        release,
        runtime_link=runtime_link,
        shared_venv=shared_venv,
    )

    assert result["status"] == "pass"
    assert result["releaseId"] == "release-id"
    assert runtime_link.is_symlink()
    assert runtime_link.resolve() == release.resolve()
    assert (release / ".venv").is_symlink()
    assert (release / ".venv").resolve() == shared_venv.resolve()
    assert verify_runtime_release(release, allowed_extra_paths=(".venv",))["status"] == "pass"
