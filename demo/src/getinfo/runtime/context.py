from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping
from urllib.parse import urlparse

from getinfo.runtime.profile import RuntimeProfile, resolve_runtime_profile


RuntimeEnvironment = Literal["production", "development", "test", "capsule"]


class UnsafeRuntimeContext(RuntimeError):
    pass


def _resolved(value: str | Path) -> Path:
    return Path(value).expanduser().resolve()


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _safe_test_database_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    database = parsed.path.rsplit("/", 1)[-1].lower()
    if host.endswith(".test"):
        return True
    return host in {"", "localhost", "127.0.0.1", "::1"} and "test" in database


@dataclass(frozen=True)
class RuntimeContext:
    environment: RuntimeEnvironment
    repo_root: Path
    runtime_root: Path
    data_root: Path
    artifact_root: Path
    report_root: Path
    database_url: str | None
    runtime_state_db: Path
    capsule_path: Path | None
    profile: RuntimeProfile

    @classmethod
    def from_environment(
        cls,
        repo_root: str | Path,
        *,
        env: Mapping[str, str] | None = None,
        profile_name: str | None = None,
    ) -> "RuntimeContext":
        values = dict(os.environ if env is None else env)
        repo = _resolved(repo_root)
        selected_profile = profile_name or values.get("GETINFO_RUNTIME_PROFILE")
        raw_environment = (values.get("GETINFO_ENV") or "").strip().lower()
        if not raw_environment:
            raw_environment = (
                "production"
                if str(selected_profile or "").startswith("vps_")
                else "development"
            )
        if raw_environment not in {"production", "development", "test", "capsule"}:
            raise UnsafeRuntimeContext(f"Unknown runtime environment: {raw_environment}")
        environment: RuntimeEnvironment = raw_environment  # type: ignore[assignment]
        if environment == "test":
            selected_profile = selected_profile or "test"
            isolation_root = _resolved(
                values.get("GETINFO_HOME")
                or values.get("GETINFO_TEST_ROOT")
                or (repo / ".getinfo-test-runtime")
            )
            values.update(
                {
                    "GETINFO_HOME": str(isolation_root),
                    "GETINFO_DATA_ROOT": str(isolation_root / "data"),
                    "GETINFO_ARTIFACT_ROOT": str(isolation_root / "artifacts/runs"),
                    "GETINFO_REPORT_ROOT": str(isolation_root / "artifacts/reports"),
                    "GETINFO_CACHE_ROOT": str(isolation_root / "data/cache"),
                    "GETINFO_SECRET_ROOT": str(isolation_root / "secrets"),
                    "GETINFO_BROWSER_PROFILE_ROOT": str(
                        isolation_root / "secrets/browser-profiles"
                    ),
                    "GETINFO_BACKUP_ROOT": str(isolation_root / "backups"),
                    "GETINFO_LOG_ROOT": str(isolation_root / "logs"),
                    "GETINFO_RUNTIME_STATE_DB": str(isolation_root / "data/runtime.sqlite"),
                    "GETINFO_CAPSULE_PATH": str(
                        isolation_root / "data/capsules/test.sqlite"
                    ),
                }
            )
        elif environment == "capsule":
            selected_profile = selected_profile or "capsule"
        profile = resolve_runtime_profile(
            selected_profile,
            env=values,
            repo_root=repo,
            load_secret_env=False,
        )
        if environment == "test":
            candidate_database = values.get("GETINFO_TEST_DATABASE_URL") or values.get(
                "GETINFO_DATABASE_URL"
            )
            if candidate_database and not _safe_test_database_url(candidate_database):
                raise UnsafeRuntimeContext(
                    "test context cannot inherit a production database; use a local, .test, or test-named database"
                )
            database_url = candidate_database
        elif environment == "capsule":
            if profile.database_url:
                raise UnsafeRuntimeContext(
                    "capsule context cannot use or inherit a database URL"
                )
            database_url = None
        else:
            database_url = profile.database_url
        runtime_state = _resolved(
            profile.runtime_state_db or (profile.paths["data"] / "runtime.sqlite")
        )
        capsule_value = values.get("GETINFO_CAPSULE_PATH")
        capsule_path = _resolved(capsule_value) if capsule_value else None
        if environment == "test" and capsule_path is None:
            capsule_path = profile.paths["data"] / "capsules/test.sqlite"
        if environment == "capsule" and capsule_path is None:
            raise UnsafeRuntimeContext("capsule context requires GETINFO_CAPSULE_PATH")
        context = cls(
            environment=environment,
            repo_root=repo,
            runtime_root=profile.paths["home"],
            data_root=profile.paths["data"],
            artifact_root=profile.paths["artifacts"],
            report_root=profile.paths["reports"],
            database_url=database_url or None,
            runtime_state_db=runtime_state,
            capsule_path=capsule_path,
            profile=profile,
        )
        context.validate()
        return context

    @classmethod
    def for_test(
        cls,
        root: str | Path,
        *,
        repo_root: str | Path | None = None,
    ) -> "RuntimeContext":
        isolated = _resolved(root)
        repo = _resolved(repo_root or isolated / "repo")
        return cls.from_environment(
            repo,
            env={
                "GETINFO_ENV": "test",
                "GETINFO_RUNTIME_PROFILE": "test",
                "GETINFO_HOME": str(isolated),
                "GETINFO_RUNTIME_STATE_DB": str(isolated / "data/runtime.sqlite"),
                "GETINFO_CAPSULE_PATH": str(isolated / "data/capsules/test.sqlite"),
            },
        )

    def validate(self) -> None:
        if self.environment != "test":
            return
        if self.database_url and not _safe_test_database_url(self.database_url):
            raise UnsafeRuntimeContext("test database URL must identify a disposable test database")
        if self.runtime_root == self.repo_root or _is_relative_to(
            self.runtime_root,
            Path("/opt/getinformation"),
        ):
            raise UnsafeRuntimeContext("test runtime root overlaps a production or repository root")
        isolated_paths = [
            self.data_root,
            self.artifact_root,
            self.report_root,
            self.runtime_state_db,
        ]
        if self.capsule_path is not None:
            isolated_paths.append(self.capsule_path)
        unsafe = [path for path in isolated_paths if not _is_relative_to(path, self.runtime_root)]
        if unsafe:
            raise UnsafeRuntimeContext(
                f"test runtime path escapes isolated root: {unsafe[0]}"
            )
