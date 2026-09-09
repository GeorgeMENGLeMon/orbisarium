from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any, Mapping


_LOADED_ENV_PATHS: set[str] = set()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def candidate_env_files(
    *,
    repo_root: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    root = Path(repo_root).expanduser() if repo_root is not None else _repo_root()
    values = os.environ if env is None else env
    candidates: list[Path] = []
    explicit = values.get("GETINFO_ENV_FILE")
    if explicit:
        candidates.append(Path(explicit).expanduser())
    secret_root = values.get("GETINFO_SECRET_ROOT")
    if secret_root:
        candidates.append(Path(secret_root).expanduser() / "env" / "getinformation.env")
    home = values.get("GETINFO_HOME")
    if home:
        candidates.append(Path(home).expanduser() / "secrets" / "env" / "getinformation.env")
    candidates.extend(
        [
            root.parent / "secrets" / "cpa-provider.env",
            root.parent / "secrets" / "cpa-provider.json.env",
            root / "secrets" / "env" / "getinformation.env",
            root / ".env",
            Path.cwd() / ".env",
        ]
    )
    deduped: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key not in seen:
            seen.add(key)
            deduped.append(path)
    return deduped


def read_runtime_env_files(
    *,
    repo_root: str | Path | None = None,
    base_env: Mapping[str, str] | None = None,
    override: bool = False,
) -> dict[str, Any]:
    """Return an enriched environment mapping without mutating process state."""

    merged = dict(os.environ if base_env is None else base_env)
    loaded: list[dict[str, Any]] = []
    for path in candidate_env_files(repo_root=repo_root, env=merged):
        if not path.exists() or not path.is_file():
            continue
        keys: list[str] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            parsed = _parse_env_line(line)
            if parsed is None:
                continue
            key, value = parsed
            if override or key not in merged:
                merged[key] = value
            keys.append(key)
        loaded.append({"path": str(path), "keys": sorted(set(keys))})
    return {
        "environment": merged,
        "loaded": loaded,
        "loadedPathCount": len(loaded),
    }


def _parse_env_line(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return None
    if stripped.startswith("export "):
        stripped = stripped[len("export ") :].strip()
    key, value = stripped.split("=", 1)
    key = key.strip()
    if not key:
        return None
    value = value.strip()
    try:
        parsed = shlex.split(value, comments=False, posix=True)
        value = parsed[0] if len(parsed) == 1 else value.strip("\"'")
    except ValueError:
        value = value.strip("\"'")
    return key, value


def load_runtime_env_files(
    *,
    repo_root: str | Path | None = None,
    override: bool = False,
) -> dict[str, Any]:
    """Load local/VPS env files into process env without exposing values.

    The returned payload intentionally contains only paths and key names, never
    secret values. Explicitly exported variables win unless `override=True`.
    """

    loaded: list[dict[str, Any]] = []
    for path in candidate_env_files(repo_root=repo_root, env=os.environ):
        cache_key = str(path.expanduser().resolve()) if path.exists() else str(path)
        if cache_key in _LOADED_ENV_PATHS:
            continue
        _LOADED_ENV_PATHS.add(cache_key)
        if not path.exists() or not path.is_file():
            continue
        keys: list[str] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for line in lines:
            parsed = _parse_env_line(line)
            if parsed is None:
                continue
            key, value = parsed
            if override or key not in os.environ:
                os.environ[key] = value
            keys.append(key)
        loaded.append({"path": str(path), "keys": sorted(set(keys))})
    return {"loaded": loaded, "loadedPathCount": len(loaded)}


def provider_credential_readiness(*, repo_root: str | Path | None = None) -> dict[str, bool]:
    load_runtime_env_files(repo_root=repo_root)
    return {
        "cpa": bool((os.environ.get("GETINFO_CPA_API_KEY") or os.environ.get("CPA_API_KEY")) and (os.environ.get("GETINFO_CPA_BASE_URL") or os.environ.get("CPA_BASE_URL"))),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "gemini": bool(
            os.environ.get("GETINFO_GEMINI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
            or os.environ.get("GOOGLE_GENERATIVE_AI_API_KEY")
            or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        ),
        "brave": bool(os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_API_KEY")),
    }
