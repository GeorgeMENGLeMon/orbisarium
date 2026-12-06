from __future__ import annotations

from pathlib import Path

from getinfo.runtime.profile import resolve_runtime_profile


def test_runtime_profile_resolves_local_dev_from_getinfo_home(tmp_path: Path) -> None:
    env = {"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "local_dev"}

    profile = resolve_runtime_profile(env=env, repo_root=tmp_path / "repo")

    assert profile.name == "local_dev"
    assert profile.paths["home"] == tmp_path / "runtime"
    assert profile.paths["repo"] == tmp_path / "repo"
    assert profile.paths["artifacts"] == tmp_path / "runtime" / "artifacts" / "runs"
    assert profile.capabilities["private_browser_sources"] is True
    assert profile.capabilities["macos_automation"] is True
    assert profile.runtime_state_db == str(tmp_path / "runtime" / "data" / "runtime.sqlite")


def test_runtime_profile_resolves_vps_public_without_macos_dependencies(tmp_path: Path) -> None:
    env = {"GETINFO_HOME": str(tmp_path / "portable"), "GETINFO_RUNTIME_PROFILE": "vps_public"}

    profile = resolve_runtime_profile(env=env, repo_root=tmp_path / "repo")

    assert profile.name == "vps_public"
    assert profile.paths["home"] == tmp_path / "portable"
    assert profile.paths["browser_profiles"] == tmp_path / "portable" / "secrets" / "browser-profiles"
    assert profile.capabilities["private_browser_sources"] is False
    assert profile.capabilities["macos_automation"] is False
    assert profile.capabilities["systemd_timers"] is True
    assert profile.service_user == "azureuser"
    assert profile.service_group == "azureuser"


def test_runtime_profile_service_identity_can_be_overridden(tmp_path: Path) -> None:
    env = {
        "GETINFO_HOME": str(tmp_path / "runtime"),
        "GETINFO_RUNTIME_PROFILE": "vps_public",
        "GETINFO_SERVICE_USER": "getinfo",
        "GETINFO_SERVICE_GROUP": "getinfo",
    }

    profile = resolve_runtime_profile(env=env, repo_root=tmp_path / "repo")

    assert profile.service_user == "getinfo"
    assert profile.service_group == "getinfo"
    assert "GETINFO_SERVICE_USER" not in profile.safe_env()


def test_runtime_profile_env_overrides_are_absolute_and_do_not_expose_secrets(tmp_path: Path) -> None:
    env = {
        "GETINFO_HOME": str(tmp_path / "runtime"),
        "GETINFO_RUNTIME_PROFILE": "portable_pc",
        "GETINFO_ARTIFACT_ROOT": str(tmp_path / "custom-artifacts"),
        "GETINFO_CACHE_ROOT": str(tmp_path / "custom-cache"),
        "GETINFO_SECRET_ROOT": str(tmp_path / "custom-secrets"),
        "CPA_API_KEY": "secret-value",
    }

    profile = resolve_runtime_profile(env=env, repo_root=tmp_path / "repo")
    exports = profile.safe_env()

    assert profile.paths["artifacts"] == tmp_path / "custom-artifacts"
    assert profile.paths["cache"] == tmp_path / "custom-cache"
    assert profile.paths["secrets"] == tmp_path / "custom-secrets"
    assert "CPA_API_KEY" not in exports
    assert exports["GETINFO_RUNTIME_PROFILE"] == "portable_pc"
    assert exports["GETINFO_ARTIFACT_ROOT"] == str(tmp_path / "custom-artifacts")
    assert exports["GETINFO_RUNTIME_STATE_DB"] == str(tmp_path / "runtime" / "data" / "runtime.sqlite")


def test_runtime_profile_loads_secret_env_file_without_exporting_database_url(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(
        'GETINFO_DATABASE_URL="postgresql://getinfo:secret-marker@127.0.0.1:5432/getinformation"\n'
        'CPA_API_KEY="must-not-export"\n',
        encoding="utf-8",
    )
    env_file.chmod(0o600)

    profile = resolve_runtime_profile(
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=tmp_path / "repo",
    )
    exports = profile.safe_env()

    assert profile.database_url == "postgresql://getinfo:secret-marker@127.0.0.1:5432/getinformation"
    assert "GETINFO_DATABASE_URL" not in exports
    assert "CPA_API_KEY" not in exports
    assert "secret-marker" not in "\n".join(exports.values())


def test_runtime_profile_auto_secret_env_does_not_import_machine_paths(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    env_file = repo / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(
        'GETINFO_HOME="/Users/mengqingliu/Project/GetInformation/getinformation-codex"\n'
        'GETINFO_ARTIFACT_ROOT="/Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/runs"\n'
        'GETINFO_DATA_ROOT="/Users/mengqingliu/Project/GetInformation/getinformation-codex/data"\n'
        'GETINFO_RUNTIME_STATE_DB="/Users/mengqingliu/Project/GetInformation/getinformation-codex/data/runtime.sqlite"\n'
        'GETINFO_DATABASE_URL="postgresql://file-value"\n',
        encoding="utf-8",
    )

    profile = resolve_runtime_profile(env={}, repo_root=repo)

    assert profile.paths["home"] == repo
    assert profile.paths["artifacts"] == repo / "artifacts" / "runs"
    assert profile.paths["data"] == repo / "data"
    assert profile.runtime_state_db == str(repo / "data" / "runtime.sqlite")
    assert profile.database_url == "postgresql://file-value"


def test_runtime_profile_process_env_overrides_secret_env_file(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_DATABASE_URL="postgresql://file-value"\n', encoding="utf-8")

    profile = resolve_runtime_profile(
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_DATABASE_URL": "postgresql://explicit-value",
        },
        repo_root=tmp_path / "repo",
    )

    assert profile.database_url == "postgresql://explicit-value"
