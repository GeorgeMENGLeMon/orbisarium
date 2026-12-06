from __future__ import annotations

import json
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from getinfo.runtime.recovery_manifest import (
    build_recovery_manifest,
    redact_manifest_for_output,
    write_recovery_manifest,
)


def _items_by_path(result: dict[str, object]) -> dict[str, dict[str, object]]:
    return {str(item["path"]): item for item in result["items"]}  # type: ignore[index]


def test_recovery_manifest_classifies_secrets_and_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("print('ok')\n", encoding="utf-8")
    (runtime / "evidence").mkdir(parents=True)
    (runtime / "evidence/source.md").write_text("evidence", encoding="utf-8")
    (runtime / "secrets").mkdir()
    (runtime / "secrets/auth.json").write_text("secret", encoding="utf-8")

    result = build_recovery_manifest(repo, runtime)

    by_path = _items_by_path(result)
    assert by_path["evidence/source.md"]["retention_class"] == "immutable_evidence"
    assert by_path["secrets/auth.json"]["retention_class"] == "secret_excluded"
    assert len(str(by_path["evidence/source.md"]["sha256"])) == 64
    assert by_path["secrets/auth.json"]["sha256"] is None
    assert result["summary"]["secret_content_field_count"] == 0  # type: ignore[index]


def test_recovery_manifest_uses_runtime_prefix_for_colliding_paths(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    (repo / "report.md").write_text("repo", encoding="utf-8")
    (runtime / "report.md").write_text("runtime", encoding="utf-8")

    result = build_recovery_manifest(repo, runtime)

    by_path = _items_by_path(result)
    assert "repo/report.md" in by_path
    assert "runtime/report.md" in by_path


def test_recovery_manifest_does_not_follow_symlinks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    outside = tmp_path / "outside.txt"
    repo.mkdir()
    runtime.mkdir()
    outside.write_text("do not traverse", encoding="utf-8")
    (runtime / "external-link").symlink_to(outside)

    result = build_recovery_manifest(repo, runtime)

    item = _items_by_path(result)["external-link"]
    assert item["kind"] == "symlink"
    assert item["sha256"] is None
    assert item["link_target"] == str(outside)


def test_recovery_manifest_is_stably_sorted(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    (repo / "z.txt").write_text("z", encoding="utf-8")
    (repo / "a.txt").write_text("a", encoding="utf-8")

    result = build_recovery_manifest(repo, runtime)

    paths = [str(item["path"]) for item in result["items"]]  # type: ignore[index]
    assert paths == sorted(paths)


def test_recovery_manifest_redacts_secret_paths_and_link_targets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    (runtime / "secrets").mkdir(parents=True)
    (runtime / "secrets/private-token-name.txt").write_text("token", encoding="utf-8")

    redacted = redact_manifest_for_output(build_recovery_manifest(repo, runtime))

    serialized = str(redacted)
    assert "private-token-name" not in serialized
    secret_item = next(
        item for item in redacted["items"] if item["retention_class"] == "secret_excluded"
    )
    assert str(secret_item["path"]).startswith("[secret_excluded:")
    assert secret_item["link_target"] is None


def test_write_recovery_manifest_creates_json_and_readable_summary(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    (runtime / "evidence").mkdir()
    (runtime / "evidence/paper.md").write_text("paper", encoding="utf-8")
    manifest = build_recovery_manifest(repo, runtime)

    result = write_recovery_manifest(manifest, tmp_path / "out", timestamp="20260710T000000Z")

    assert result["json_path"].is_file()
    assert result["markdown_path"].is_file()
    summary = result["markdown_path"].read_text(encoding="utf-8")
    assert "# GetInformation Recovery Manifest" in summary
    assert "immutable_evidence" in summary
    assert "paper.md" in summary


def test_recovery_manifest_cli_writes_artifacts_without_printing_secret_paths(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    output = tmp_path / "artifacts"
    repo.mkdir()
    (runtime / "secrets").mkdir(parents=True)
    (repo / "README.md").write_text("repo", encoding="utf-8")
    (runtime / "secrets/private-cookie-name").write_text("cookie", encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/build_recovery_manifest.py",
            "--repo-root",
            str(repo),
            "--runtime-root",
            str(runtime),
            "--output-root",
            str(output),
            "--timestamp",
            "20260710T010000Z",
            "--dry-run",
        ],
        cwd=Path(__file__).parents[1],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "pass"
    assert Path(payload["json_path"]).is_file()
    assert "private-cookie-name" not in completed.stdout


def test_recovery_manifest_classifies_test_runs_before_general_runs(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    test_run = runtime / "artifacts/runs/2026-07-10/test_contract_runner/run.sqlite"
    test_run.parent.mkdir(parents=True)
    test_run.write_text("fixture", encoding="utf-8")

    item = _items_by_path(build_recovery_manifest(repo, runtime))[
        "artifacts/runs/2026-07-10/test_contract_runner/run.sqlite"
    ]

    assert item["retention_class"] == "ephemeral"


def test_recovery_manifest_treats_private_captures_as_immutable_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    capture = runtime / "artifacts/private-social-full-crawl/2026-07-10/raw.json"
    capture.parent.mkdir(parents=True)
    capture.write_text("{}", encoding="utf-8")

    item = _items_by_path(build_recovery_manifest(repo, runtime))[
        "artifacts/private-social-full-crawl/2026-07-10/raw.json"
    ]

    assert item["retention_class"] == "immutable_evidence"


def test_recovery_manifest_prunes_git_and_previous_recovery_outputs(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / ".git/objects").mkdir(parents=True)
    (repo / ".git/objects/object").write_text("git", encoding="utf-8")
    old_manifest = runtime / "artifacts/recovery/old/manifest.json"
    old_manifest.parent.mkdir(parents=True)
    old_manifest.write_text("{}", encoding="utf-8")

    paths = _items_by_path(build_recovery_manifest(repo, runtime))

    assert not any(".git" in path for path in paths)
    assert not any("artifacts/recovery" in path for path in paths)


def test_recovery_manifest_detects_file_changed_while_hashing(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    changing = repo / "changing.txt"
    changing.write_text("before", encoding="utf-8")

    def mutate_while_hashing(path: Path) -> str:
        path.write_text("after with a different size", encoding="utf-8")
        return "0" * 64

    monkeypatch.setattr("getinfo.runtime.recovery_manifest._sha256", mutate_while_hashing)
    result = build_recovery_manifest(repo, runtime)

    item = _items_by_path(result)["changing.txt"]
    assert item["error_type"] == "changed_during_scan"
    assert item["sha256"] is None
    assert result["status"] == "completed_with_gaps"


def test_write_recovery_manifest_writes_digest_sidecar(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    (repo / "README.md").write_text("repo", encoding="utf-8")

    result = write_recovery_manifest(
        build_recovery_manifest(repo, runtime),
        tmp_path / "out",
        timestamp="20260710T020000Z",
    )

    digest = result["sha256_path"].read_text(encoding="utf-8").split()[0]
    assert digest == hashlib.sha256(result["json_path"].read_bytes()).hexdigest()


def test_recovery_manifest_missing_roots_cannot_report_pass(tmp_path: Path) -> None:
    result = build_recovery_manifest(tmp_path / "missing-repo", tmp_path / "missing-runtime")

    assert result["status"] == "completed_with_gaps"
    assert result["summary"]["error_count"] == 2
    assert {error["source_root"] for error in result["root_errors"]} == {"repo", "runtime"}


def test_recovery_manifest_secret_root_never_hashes_children(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    secret_root = tmp_path / "secrets"
    repo.mkdir()
    secret_root.mkdir()
    (secret_root / "auth.json").write_text("secret", encoding="utf-8")

    item = _items_by_path(build_recovery_manifest(repo, secret_root))["auth.json"]

    assert item["retention_class"] == "secret_excluded"
    assert item["sha256"] is None


def test_recovery_manifest_does_not_follow_symlinked_secret_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    target = tmp_path / "actual-profile"
    secret_root = tmp_path / "browser-profiles"
    repo.mkdir()
    target.mkdir()
    (target / "Preferences").write_text("private browser state", encoding="utf-8")
    secret_root.symlink_to(target, target_is_directory=True)

    def fail_if_hashed(path: Path) -> str:
        raise AssertionError(f"secret content was hashed: {path}")

    monkeypatch.setattr("getinfo.runtime.recovery_manifest._sha256", fail_if_hashed)

    result = build_recovery_manifest(repo, secret_root)

    assert result["status"] == "pass"
    runtime_items = [
        item for item in result["items"] if item["source_root"] == "runtime"
    ]
    assert len(runtime_items) == 1
    assert runtime_items[0]["kind"] == "symlink"
    assert runtime_items[0]["retention_class"] == "secret_excluded"
    assert runtime_items[0]["sha256"] is None


def test_recovery_manifest_records_traversal_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()

    def failing_walk(root, *, topdown, onerror, followlinks):
        onerror(PermissionError(f"cannot traverse {root}"))
        return iter(())

    monkeypatch.setattr("getinfo.runtime.recovery_manifest.os.walk", failing_walk)

    result = build_recovery_manifest(repo, runtime)

    assert result["status"] == "completed_with_gaps"
    assert result["summary"]["error_count"] == 2
    assert {error["reason"] for error in result["root_errors"]} == {"traversal_error"}


def test_recovery_manifest_publish_is_all_or_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    runtime.mkdir()
    original_write_text = Path.write_text
    calls = 0

    def fail_on_third_write(path: Path, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("simulated interrupted sidecar write")
        return original_write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_on_third_write)

    with pytest.raises(OSError, match="interrupted sidecar"):
        write_recovery_manifest(
            build_recovery_manifest(repo, runtime),
            tmp_path / "out",
            timestamp="20260710T040000Z",
        )

    assert not (tmp_path / "out/20260710T040000Z").exists()


def test_recovery_manifest_keeps_test_source_code(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    source_test = repo / "tests/test_recovery_manifest.py"
    source_test.parent.mkdir(parents=True)
    runtime.mkdir()
    source_test.write_text("def test_safety(): pass\n", encoding="utf-8")

    item = _items_by_path(build_recovery_manifest(repo, runtime))[
        "tests/test_recovery_manifest.py"
    ]

    assert item["retention_class"] == "source_or_configuration"


def test_recovery_manifest_output_redacts_all_symlink_targets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    secret_root = tmp_path / ".secrets"
    repo.mkdir()
    runtime.mkdir()
    secret_root.mkdir()
    (secret_root / "token").write_text("secret", encoding="utf-8")
    (repo / "innocent-link").symlink_to(secret_root / "token")

    redacted = redact_manifest_for_output(build_recovery_manifest(repo, runtime))

    link = next(item for item in redacted["items"] if item["kind"] == "symlink")
    assert link["link_target"] is None
    assert ".secrets" not in str(redacted)


def test_recovery_manifest_cli_defaults_to_dry_run_inventory(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    output = tmp_path / "artifacts"
    repo.mkdir()
    runtime.mkdir()

    completed = subprocess.run(
        [
            sys.executable,
            "scripts/build_recovery_manifest.py",
            "--repo-root",
            str(repo),
            "--runtime-root",
            str(runtime),
            "--output-root",
            str(output),
            "--timestamp",
            "20260710T030000Z",
        ],
        cwd=Path(__file__).parents[1],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0
    assert json.loads(completed.stdout)["mode"] == "dry_run_inventory"


def test_gitignore_protects_generic_browser_profile_directories() -> None:
    ignore = (Path(__file__).parents[1] / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert "browser-profiles/" in ignore
