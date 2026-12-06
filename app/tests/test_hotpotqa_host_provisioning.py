from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "provision_hotpotqa_host.sh"


def _script_text() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def _write_fake_command(directory: Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text(f"#!/usr/bin/env bash\nset -eu\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _run_with_fake_path(
    tmp_path: Path,
    *args: str,
    fake_euid: int,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    mutation_log = tmp_path / "mutations.log"
    _write_fake_command(
        fake_bin,
        "id",
        f'if [[ "${{1:-}}" == "-u" && "$#" -eq 1 ]]; then echo {fake_euid}; exit 0; fi\n'
        "exit 1",
    )
    _write_fake_command(fake_bin, "getent", "exit 2")
    _write_fake_command(fake_bin, "stat", "exit 1")
    for command in ("groupadd", "useradd", "install", "chown", "chmod", "mv"):
        _write_fake_command(
            fake_bin,
            command,
            f'printf "%s\\n" "{command} $*" >> "{mutation_log}"\nexit 99',
        )
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    completed = subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    return completed, mutation_log


def test_script_has_valid_bash_syntax() -> None:
    assert SCRIPT.is_file()
    completed = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_apply_rejects_non_root_before_any_mutation(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("never exercise host --apply from a root test process")
    completed, mutation_log = _run_with_fake_path(
        tmp_path,
        "--apply",
        fake_euid=1000,
    )

    assert completed.returncode != 0
    assert "root" in completed.stderr.lower()
    assert not mutation_log.exists()


def test_check_is_read_only_even_when_host_is_not_ready(tmp_path: Path) -> None:
    completed, mutation_log = _run_with_fake_path(
        tmp_path,
        "--check",
        fake_euid=1000,
    )

    assert completed.returncode != 0
    assert not mutation_log.exists()


def test_cli_is_fail_closed_and_exposes_only_check_and_apply(tmp_path: Path) -> None:
    completed, mutation_log = _run_with_fake_path(
        tmp_path,
        "--unknown",
        fake_euid=1000,
    )

    assert completed.returncode == 2
    assert "--check" in completed.stderr
    assert "--apply" in completed.stderr
    assert not mutation_log.exists()


def test_root_gate_and_command_resolution_do_not_trust_caller_path() -> None:
    text = _script_text()

    assert '[[ "${MODE}" == "--apply" && "${EUID}" -ne 0 ]]' in text
    assert 'PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"' in text
    assert "export PATH" in text
    assert "LC_ALL=C" in text
    assert "export LC_ALL" in text


def test_user_contract_uses_distinct_nologin_primary_groups() -> None:
    text = _script_text()

    assert 'PREDICT_USER="getinfo-predict"' in text
    assert 'EVAL_USER="getinfo-eval"' in text
    assert "groupadd --system" in text
    assert "useradd --system" in text
    assert "--gid" in text
    assert "--no-create-home" in text
    assert "--shell" in text
    assert "nologin" in text
    assert "validate_service_identity" in text
    assert "validate_distinct_identities" in text
    assert '[[ "${home}" != "/nonexistent" ]]' in text
    assert re.search(r"primary.+group", text, re.IGNORECASE)
    assert re.search(r"shared.+(?:uid|gid)|(?:uid|gid).+shared", text, re.IGNORECASE)


def test_directory_contract_is_root_owned_and_least_privilege() -> None:
    text = _script_text()

    for path in (
        "/opt/getinformation-hotpotqa",
        "/opt/getinformation-hotpotqa/runtime",
        "/opt/getinformation-hotpotqa/runtime/code",
        "/opt/getinformation-hotpotqa/runtime/dependencies",
        "/opt/getinformation-hotpotqa/runtime/source-capsules",
        "/opt/getinformation-hotpotqa/runtime/operator-state",
        "/opt/getinformation-hotpotqa/runtime/runs",
        "/opt/getinformation-hotpotqa/runtime/authority",
        "/opt/getinformation-hotpotqa/runtime/authority/receipts",
        "/opt/getinformation-hotpotqa/runtime/authority/provider-events",
        "/opt/getinformation-hotpotqa/data",
        "/opt/getinformation-hotpotqa/artifacts",
        "/opt/getinformation-hotpotqa/secrets/hotpotqa",
    ):
        assert path in text
    assert "0711" in text
    assert "0700" in text
    assert "root:root" in text
    assert "validate_directory" in text
    assert "validate_secure_parent" in text
    assert re.search(r"symlink", text, re.IGNORECASE)
    assert 'INSTALL_PARENT="/opt"' in text
    assert 'HOTPOTQA_HOME="/opt/getinformation-hotpotqa"' in text
    assert 'SECRET_PARENT="/opt/getinformation-hotpotqa/secrets"' in text
    assert 'ensure_directory "${HOTPOTQA_HOME}" 0711' in text
    assert 'ensure_directory "${RUNTIME_PARENT}" 0711' in text
    assert 'ensure_directory "${CODE_ROOT}" 0711' in text
    assert 'ensure_directory "${DEPENDENCY_ROOT}" 0711' in text
    assert 'ensure_directory "${SOURCE_ROOT}" 0700' in text
    assert 'ensure_directory "${OPERATOR_STATE_ROOT}" 0700' in text
    assert 'ensure_directory "${DATA_ROOT}" 0700' in text
    assert 'ensure_directory "${ARTIFACTS_ROOT}" 0700' in text
    assert 'ensure_directory "${SECRET_PARENT}" 0700' in text
    assert 'validate_directory "${RUNTIME_PARENT}" 0711' in text
    assert 'validate_directory "${SECRET_PARENT}" 0700' in text


def test_authority_key_is_atomic_secret_and_existing_keys_are_validated() -> None:
    text = _script_text()

    assert "/opt/getinformation-hotpotqa/secrets/hotpotqa/authority.key" in text
    assert "os.O_CREAT" in text
    assert "os.O_EXCL" in text
    assert "os.O_NOFOLLOW" in text
    assert "secrets.token_bytes(32)" in text
    assert "os.fsync" in text
    assert "os.fchown" in text
    assert "os.fchmod" in text
    assert "if written <= 0:" in text
    assert "validate_authority_key" in text
    for stat_field in ("%F", "%u", "%g", "%a", "%s", "%h"):
        assert stat_field in text
    assert re.search(r"regular file", text, re.IGNORECASE)
    assert "0600" in text
    assert re.search(r"32", text)
    assert not re.search(r"(?:cat|head|tail|less)\s+[^\n]*authority\.key", text)
    assert not re.search(r"(?:echo|printf)\s+[^\n]*(?:authority_key|AUTHORITY_KEY)", text)


def test_embedded_key_creator_is_non_overwriting_and_silent(tmp_path: Path) -> None:
    text = _script_text()
    match = re.search(r"<<'PY'\n(?P<code>.*?)\nPY\n", text, re.DOTALL)
    assert match is not None
    code = "import os\nos.fchown = lambda fd, uid, gid: None\n" + match.group("code")
    key_path = tmp_path / "authority.key"

    first = subprocess.run(
        [sys.executable, "-c", code, str(key_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    assert first.stdout == ""
    original = key_path.read_bytes()
    assert len(original) == 32
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600

    second = subprocess.run(
        [sys.executable, "-c", code, str(key_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert second.returncode != 0
    assert key_path.read_bytes() == original


def test_apply_is_idempotent_by_checking_before_creation_and_revalidating() -> None:
    text = _script_text()

    assert "ensure_service_identity" in text
    assert "ensure_directory" in text
    assert "ensure_authority_key" in text
    assert re.search(
        r"ensure_authority_key\(\).*?if\s+path_exists_no_follow.+?validate_authority_key",
        text,
        re.DOTALL,
    )
    assert text.count("check_all") >= 2


def test_script_has_no_out_of_scope_operational_side_effects() -> None:
    text = _script_text().lower()

    for forbidden in (
        "systemctl",
        "timer",
        "collector",
        "cpa_api_key",
        "getinfo_cpa",
        "cliproxy",
        "sub2api",
        "rm -rf",
        "artifacts/",
    ):
        assert forbidden not in text
