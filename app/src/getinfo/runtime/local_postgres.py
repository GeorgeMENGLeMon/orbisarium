from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol

from getinfo.runtime.db import init_runtime_database
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.readiness import run_runtime_readiness
from getinfo.utils import utc_now, write_json


class ProcessResult(Protocol):
    returncode: int
    stdout: str
    stderr: str


class Runner(Protocol):
    def __call__(self, command: list[str], **kwargs: Any) -> ProcessResult:
        ...


@dataclass
class _SimpleResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


VALID_PG_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def _default_runner(command: list[str], **kwargs: Any) -> ProcessResult:
    return subprocess.run(command, text=True, capture_output=True, check=False, **kwargs)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _check_name(value: str, *, kind: str) -> str:
    if not VALID_PG_NAME.match(value):
        raise ValueError(f"Unsafe PostgreSQL {kind}: {value!r}")
    return value


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _run(
    runner: Runner,
    command: list[str],
    *,
    execute: bool,
    commands: list[list[str]],
    timeout: float = 120.0,
) -> ProcessResult:
    commands.append(command)
    if not execute:
        return _SimpleResult(returncode=0)
    return runner(command, timeout=timeout)


def _scalar_psql(runner: Runner, sql: str, *, execute: bool, commands: list[list[str]]) -> str:
    proc = _run(
        runner,
        ["sudo", "-u", "postgres", "psql", "-tAc", sql],
        execute=execute,
        commands=commands,
        timeout=60.0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return (proc.stdout or "").strip()


def _env_line(key: str, value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'{key}="{escaped}"'


def _upsert_env_file(path: Path, values: dict[str, str], *, execute: bool) -> dict[str, Any]:
    if not execute:
        return {"status": "dry_run", "path": str(path), "updated_keys": sorted(values)}
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    keys = set(values)
    output: list[str] = []
    seen: set[str] = set()
    for line in existing:
        stripped = line.strip()
        key = stripped.split("=", 1)[0].removeprefix("export ").strip() if "=" in stripped else ""
        if key in keys:
            output.append(_env_line(key, values[key]))
            seen.add(key)
        else:
            output.append(line)
    for key in sorted(keys - seen):
        output.append(_env_line(key, values[key]))
    path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return {"status": "pass", "path": str(path), "updated_keys": sorted(values)}


def _service_user_default(profile_service_user: str | None) -> str:
    return profile_service_user or os.environ.get("USER") or "getinfo"


def bootstrap_local_postgres_primary(
    *,
    profile_name: str | None = None,
    repo_root: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    database_name: str = "getinformation",
    role_name: str | None = None,
    install_missing: bool = False,
    execute: bool = False,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Provision local socket PostgreSQL as the production primary DB.

    The default URL uses Unix socket peer authentication:
    `postgresql:///getinformation?host=/var/run/postgresql`.
    It contains no password and keeps Postgres private to the VPS.
    """

    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    db_name = _check_name(database_name, kind="database name")
    role = _check_name(role_name or _service_user_default(profile.service_user), kind="role name")
    now = timestamp or utc_now()
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"local-postgres-bootstrap-{_artifact_stamp(now)}.json"
    )
    run = runner or _default_runner
    commands: list[list[str]] = []
    checks: list[dict[str, Any]] = []

    psql_path = shutil.which("psql")
    pg_isready_path = shutil.which("pg_isready")
    checks.append({"id": "command.psql", "status": "pass" if psql_path else "fail", "path": psql_path or ""})
    checks.append({"id": "command.pg_isready", "status": "pass" if pg_isready_path else "fail", "path": pg_isready_path or ""})
    if (not psql_path or not pg_isready_path) and not install_missing:
        status = "blocked_missing_postgres_client"
        result = {
            "schemaVersion": 1,
            "status": status,
            "profile": profile.name,
            "database": db_name,
            "role": role,
            "execute": execute,
            "checks": checks,
            "commands": commands,
            "artifactPath": str(artifact_path),
            "createdAt": now,
        }
        write_json(artifact_path, result)
        return result

    if install_missing:
        proc = _run(
            run,
            ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "update"],
            execute=execute,
            commands=commands,
            timeout=900.0,
        )
        if execute and proc.returncode != 0:
            checks.append({"id": "apt.update", "status": "fail", "error": proc.stderr[-600:]})
        proc = _run(
            run,
            ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "postgresql"],
            execute=execute,
            commands=commands,
            timeout=1200.0,
        )
        if execute and proc.returncode != 0:
            checks.append({"id": "apt.install_postgresql", "status": "fail", "error": proc.stderr[-600:]})

    proc = _run(
        run,
        ["sudo", "systemctl", "enable", "--now", "postgresql"],
        execute=execute,
        commands=commands,
        timeout=180.0,
    )
    checks.append(
        {
            "id": "service.postgresql_started",
            "status": "pass" if (not execute or proc.returncode == 0) else "fail",
            **({"error": proc.stderr[-600:]} if execute and proc.returncode != 0 else {}),
        }
    )
    proc = _run(run, ["pg_isready", "-q"], execute=execute, commands=commands, timeout=30.0)
    checks.append(
        {
            "id": "postgres.ready",
            "status": "pass" if (not execute or proc.returncode == 0) else "fail",
            **({"error": proc.stderr[-600:] or proc.stdout[-600:]} if execute and proc.returncode != 0 else {}),
        }
    )

    database_url = f"postgresql:///{db_name}?host=/var/run/postgresql"
    env_file = profile.paths["secrets"] / "env" / "getinformation.env"
    if execute and any(check["status"] == "fail" for check in checks):
        status = "failed_postgres_service"
    else:
        try:
            role_exists = _scalar_psql(
                run,
                f"SELECT 1 FROM pg_roles WHERE rolname = {_sql_literal(role)}",
                execute=execute,
                commands=commands,
            )
            if role_exists != "1":
                proc = _run(
                    run,
                    ["sudo", "-u", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-c", f"CREATE ROLE {_sql_ident(role)} LOGIN"],
                    execute=execute,
                    commands=commands,
                    timeout=60.0,
                )
                if execute and proc.returncode != 0:
                    raise RuntimeError(proc.stderr.strip() or "CREATE ROLE failed")
            db_exists = _scalar_psql(
                run,
                f"SELECT 1 FROM pg_database WHERE datname = {_sql_literal(db_name)}",
                execute=execute,
                commands=commands,
            )
            if db_exists != "1":
                proc = _run(
                    run,
                    ["sudo", "-u", "postgres", "createdb", "-O", role, db_name],
                    execute=execute,
                    commands=commands,
                    timeout=60.0,
                )
                if execute and proc.returncode != 0:
                    raise RuntimeError(proc.stderr.strip() or "createdb failed")
            proc = _run(
                run,
                [
                    "sudo",
                    "-u",
                    "postgres",
                    "psql",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    f"ALTER DATABASE {_sql_ident(db_name)} OWNER TO {_sql_ident(role)}",
                ],
                execute=execute,
                commands=commands,
                timeout=60.0,
            )
            if execute and proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or "ALTER DATABASE failed")
            env_update = _upsert_env_file(env_file, {"GETINFO_DATABASE_URL": database_url}, execute=execute)
            readiness_command_resolver = None
            if not execute:
                readiness_command_resolver = lambda command: shutil.which(command) or (
                    f"/planned/{command}" if command == "systemctl" else None
                )
            readiness = run_runtime_readiness(
                profile_name=profile.name,
                env={**dict(env or {}), "GETINFO_HOME": str(profile.paths["home"]), "GETINFO_DATABASE_URL": database_url},
                repo_root=repo,
                command_resolver=readiness_command_resolver,
                require_database_url=True,
                timestamp=now,
            )
            db_init = init_runtime_database(
                profile.name,
                env={**dict(env or {}), "GETINFO_HOME": str(profile.paths["home"]), "GETINFO_DATABASE_URL": database_url},
                repo_root=repo,
                dry_run=not execute,
                runner=run,
            )
            status = "pass" if readiness["status"] == "pass" and db_init["status"] in {"passed", "dry_run"} else "failed"
            checks.extend(
                [
                    {"id": "env.database_url_written", "status": env_update["status"], "path": env_update["path"]},
                    {"id": "readiness.database_url", "status": readiness["status"]},
                    {"id": "postgres.schema_initialized", "status": db_init["status"]},
                ]
            )
        except Exception as exc:
            status = "failed"
            checks.append({"id": "postgres.bootstrap_exception", "status": "fail", "error_type": exc.__class__.__name__, "error": str(exc)})

    result = {
        "schemaVersion": 1,
        "status": status,
        "profile": profile.name,
        "database": db_name,
        "role": role,
        "databaseUrlConfigured": status == "pass",
        "databaseUrlPreview": f"postgresql:///{db_name}?host=/var/run/postgresql",
        "execute": execute,
        "installMissing": install_missing,
        "checks": checks,
        "commands": commands,
        "artifactPath": str(artifact_path),
        "createdAt": now,
    }
    write_json(artifact_path, result)
    return result
