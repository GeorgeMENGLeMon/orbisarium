"""Auditable OS-isolation policy for the HotpotQA production experiment.

This module describes and validates execution policy.  It deliberately does not
provision operating-system users, install namespace rules, or launch a worker.
The caller remains responsible for enforcing the prediction egress ACL recorded
in the policy identity before treating a run as production evidence.
"""

from __future__ import annotations

import grp
import hashlib
import json
import os
import pwd
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


POLICY_SCHEMA_VERSION = "hotpotqa-os-isolation/v1"
DEFAULT_SAFE_PATH = "/usr/bin:/bin"
DEFAULT_SAFE_ENV = ("LANG", "LC_ALL", "TZ")
_CREDENTIAL_MARKERS = (
    "API_KEY",
    "APIKEY",
    "AUTH",
    "BEARER",
    "CREDENTIAL",
    "PASSWORD",
    "SECRET",
    "SESSION",
    "TOKEN",
)


class IsolationPolicyError(ValueError):
    """Raised when an isolation policy cannot provide its stated guarantees."""


@dataclass(frozen=True)
class HotpotQAIsolationConfig:
    """Production identity and binary configuration, without provisioning."""

    prediction_user: str = "getinfo-predict"
    prediction_group: str = "getinfo-predict"
    evaluation_user: str = "getinfo-eval"
    evaluation_group: str = "getinfo-eval"
    provider_gateway_url: str = "http://127.0.0.1:8081/v1"
    setpriv_path: Path = Path("/usr/bin/setpriv")
    systemd_run_path: Path = Path("/usr/bin/systemd-run")
    unshare_path: Path = Path("/usr/bin/unshare")
    umask_wrapper_path: Path = Path(__file__).with_name("hotpotqa_umask_exec.py")
    safe_path: str = DEFAULT_SAFE_PATH
    safe_environment_allowlist: tuple[str, ...] = DEFAULT_SAFE_ENV
    worker_pythonpath: tuple[Path, ...] = ()


@dataclass(frozen=True)
class HotpotQAIsolationPaths:
    """Filesystem objects whose access matrix is required by the two phases."""

    evaluator_gold_path: Path
    prediction_output_dir: Path
    evaluation_output_dir: Path
    secret_paths: tuple[Path, ...] = ()
    prediction_inputs: tuple[Path, ...] = ()
    evaluation_inputs: tuple[Path, ...] = ()


@dataclass(frozen=True)
class _Identity:
    user: str
    group: str
    uid: int
    gid: int


@dataclass(frozen=True)
class HotpotQAExecutionInvocation:
    argv: tuple[str, ...]
    environment: dict[str, str]
    stdin_payload: str
    sensitive_values: tuple[str, ...]


@dataclass(frozen=True)
class HotpotQAExecutionPolicy:
    """Immutable command and environment policy for one experiment phase."""

    phase: str
    user: str
    group: str
    uid: int
    gid: int
    setpriv_path: Path
    systemd_run_path: Path | None
    unshare_path: Path | None
    umask_wrapper_path: Path
    safe_path: str
    safe_environment_allowlist: tuple[str, ...]
    worker_pythonpath: tuple[Path, ...]
    network_mode: str
    loopback_available: bool
    provider_gateway_url: str | None = None
    egress_enforcement: str = "none"

    def sanitize_environment(self, source: Mapping[str, str]) -> dict[str, str]:
        """Return a fresh, allowlisted environment with no provider credentials."""

        clean = {
            "HOME": "/nonexistent",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PATH": self.safe_path,
        }
        for name in self.safe_environment_allowlist:
            if name in {"HOME", "PATH"} or _looks_like_credential(name):
                continue
            value = source.get(name)
            if value is not None and "\x00" not in value:
                clean[name] = value
        if self.worker_pythonpath:
            clean["PYTHONPATH"] = os.pathsep.join(
                str(path) for path in self.worker_pythonpath
            )
        if self.provider_gateway_url is not None:
            clean["GETINFO_PROVIDER_GATEWAY_URL"] = self.provider_gateway_url
        return clean

    def build_argv(self, command: Sequence[str]) -> tuple[str, ...]:
        """Build an argv vector; no item is evaluated by a shell."""

        return self._build_argv(command, reset_environment=True)

    def build_invocation(
        self,
        command: Sequence[str],
        *,
        source_environment: Mapping[str, str],
        gateway_capability_token: str | None = None,
    ) -> HotpotQAExecutionInvocation:
        """Build the only supported environment-bearing worker invocation.

        The prediction child receives an ephemeral localhost-gateway capability,
        never an upstream provider credential. Evaluation receives no capability.
        """

        worker_environment = self.sanitize_environment(source_environment)
        sensitive_values: tuple[str, ...] = ()
        if self.phase == "prediction":
            token = str(gateway_capability_token or "").strip()
            if len(token) < 24 or "\x00" in token:
                raise IsolationPolicyError(
                    "prediction requires a valid ephemeral gateway capability"
                )
            if self.provider_gateway_url is None:
                raise IsolationPolicyError(
                    "prediction requires a configured localhost provider gateway"
                )
            worker_environment["GETINFO_CPA_BASE_URL"] = self.provider_gateway_url
            worker_environment["GETINFO_CPA_API_KEY"] = token
            sensitive_values = (token,)
        elif gateway_capability_token is not None:
            raise IsolationPolicyError(
                "evaluation must not receive a provider gateway capability"
            )
        stdin_payload = json.dumps(
            {
                "schema_version": 1,
                "environment": worker_environment,
            },
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ) + "\n"
        return HotpotQAExecutionInvocation(
            argv=self._build_argv(command, reset_environment=True),
            environment={
                "HOME": "/nonexistent",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "PATH": self.safe_path,
            },
            stdin_payload=stdin_payload,
            sensitive_values=sensitive_values,
        )

    def _build_argv(
        self,
        command: Sequence[str],
        *,
        reset_environment: bool,
    ) -> tuple[str, ...]:
        """Build a privilege-drop argv, optionally resetting the environment."""

        normalized = _validate_command(command)
        controls = (
            str(self.setpriv_path),
            f"--reuid={self.uid}",
            f"--regid={self.gid}",
            "--clear-groups",
            "--no-new-privs",
            "--inh-caps=-all",
            "--ambient-caps=-all",
            "--bounding-set=-all",
        )
        private_umask_command = (
            normalized[0],
            str(self.umask_wrapper_path),
            "--environment-stdin",
            "--",
            *normalized,
        )
        privilege_drop = (
            *controls,
            *(("--reset-env",) if reset_environment else ()),
            "--",
            *private_umask_command,
        )
        if self.unshare_path is None:
            if self.systemd_run_path is None:
                return privilege_drop
            return (
                str(self.systemd_run_path),
                "--quiet",
                "--wait",
                "--pipe",
                "--collect",
                "--service-type=exec",
                "--property=IPAddressDeny=any",
                "--property=IPAddressAllow=localhost",
                "--property=NoNewPrivileges=yes",
                "--property=UMask=0077",
                "--",
                *privilege_drop,
            )
        return (str(self.unshare_path), "--net", "--", *privilege_drop)

    def identity_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "phase": self.phase,
            "identity": {
                "user": self.user,
                "group": self.group,
                "uid": self.uid,
                "gid": self.gid,
            },
            "setpriv_path": str(self.setpriv_path),
            "systemd_run_path": (
                str(self.systemd_run_path) if self.systemd_run_path else None
            ),
            "unshare_path": str(self.unshare_path) if self.unshare_path else None,
            "umask_wrapper_path": str(self.umask_wrapper_path),
            "loopback_available": self.loopback_available,
            "privilege_controls": {
                "clear_supplementary_groups": True,
                "drop_all_capability_sets": True,
                "no_new_privileges": True,
                "umask": "077",
                "umask_enforcement": "post_privilege_drop_exec_wrapper",
            },
            "environment": {
                "allowlist": list(self.safe_environment_allowlist),
                "fixed_home": "/nonexistent",
                "fixed_path": self.safe_path,
                "upstream_provider_credentials_allowed": False,
                "ephemeral_gateway_capability": (
                    "required_in_sanitized_environment"
                    if self.phase == "prediction"
                    else "forbidden"
                ),
            },
            "worker_pythonpath": [str(path) for path in self.worker_pythonpath],
            "network": {
                "mode": self.network_mode,
                "loopback_available": self.loopback_available,
                "egress_enforcement": self.egress_enforcement,
            },
        }
        if self.provider_gateway_url is not None:
            payload["provider_gateway_url"] = self.provider_gateway_url
        return payload


@dataclass(frozen=True)
class HotpotQAIsolationPolicies:
    prediction: HotpotQAExecutionPolicy
    evaluation: HotpotQAExecutionPolicy

    def identity_payload(self) -> dict[str, Any]:
        return {
            "schema_version": POLICY_SCHEMA_VERSION,
            "provisions_operating_system_state": False,
            "prediction": self.prediction.identity_payload(),
            "evaluation": self.evaluation.identity_payload(),
        }

    def identity_sha256(self) -> str:
        encoded = json.dumps(
            self.identity_payload(),
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class HotpotQAIsolationPreflight:
    ok: bool
    policy_sha256: str
    checked_paths: int


PasswdResolver = Callable[[str], Any]
GroupResolver = Callable[[str], Any]
MetadataResolver = Callable[[Path], Any]


def build_hotpotqa_isolation_policies(
    config: HotpotQAIsolationConfig,
    *,
    passwd_resolver: PasswdResolver = pwd.getpwnam,
    group_resolver: GroupResolver = grp.getgrnam,
    binary_resolver: MetadataResolver = os.lstat,
    pythonpath_resolver: MetadataResolver = os.lstat,
) -> HotpotQAIsolationPolicies:
    """Resolve and validate immutable prediction/evaluation policies."""

    gateway_url = _normalize_local_gateway_url(config.provider_gateway_url)
    _validate_safe_environment_allowlist(config.safe_environment_allowlist)
    setpriv_path = _validate_production_binary(config.setpriv_path, binary_resolver)
    systemd_run_path = _validate_production_binary(
        config.systemd_run_path,
        binary_resolver,
    )
    unshare_path = _validate_production_binary(config.unshare_path, binary_resolver)
    umask_wrapper_path = _validate_production_readable_file(
        config.umask_wrapper_path,
        binary_resolver,
        label="HotpotQA umask wrapper",
    )
    worker_pythonpath = _validate_worker_pythonpath(
        config.worker_pythonpath,
        pythonpath_resolver,
    )
    prediction = _resolve_identity(
        config.prediction_user,
        config.prediction_group,
        passwd_resolver,
        group_resolver,
    )
    evaluation = _resolve_identity(
        config.evaluation_user,
        config.evaluation_group,
        passwd_resolver,
        group_resolver,
    )
    if prediction.uid == evaluation.uid or prediction.gid == evaluation.gid:
        raise IsolationPolicyError(
            "prediction and evaluation must use distinct user and group identities"
        )

    allowlist = tuple(sorted(set(config.safe_environment_allowlist)))
    return HotpotQAIsolationPolicies(
        prediction=HotpotQAExecutionPolicy(
            phase="prediction",
            user=prediction.user,
            group=prediction.group,
            uid=prediction.uid,
            gid=prediction.gid,
            setpriv_path=setpriv_path,
            systemd_run_path=systemd_run_path,
            unshare_path=None,
            umask_wrapper_path=umask_wrapper_path,
            safe_path=config.safe_path,
            safe_environment_allowlist=allowlist,
            worker_pythonpath=worker_pythonpath,
            network_mode="loopback_gateway_only",
            loopback_available=True,
            provider_gateway_url=gateway_url,
            egress_enforcement="systemd_unit_ip_deny_any_allow_loopback",
        ),
        evaluation=HotpotQAExecutionPolicy(
            phase="evaluation",
            user=evaluation.user,
            group=evaluation.group,
            uid=evaluation.uid,
            gid=evaluation.gid,
            setpriv_path=setpriv_path,
            systemd_run_path=None,
            unshare_path=unshare_path,
            umask_wrapper_path=umask_wrapper_path,
            safe_path=config.safe_path,
            safe_environment_allowlist=allowlist,
            worker_pythonpath=worker_pythonpath,
            network_mode="isolated_no_loopback",
            loopback_available=False,
            egress_enforcement="new_network_namespace_loopback_down",
        ),
    )


def preflight_hotpotqa_isolation(
    policies: HotpotQAIsolationPolicies,
    paths: HotpotQAIsolationPaths,
    *,
    stat_resolver: MetadataResolver = os.lstat,
) -> HotpotQAIsolationPreflight:
    """Validate the phase-specific filesystem access matrix."""

    prediction = _Identity(
        policies.prediction.user,
        policies.prediction.group,
        policies.prediction.uid,
        policies.prediction.gid,
    )
    evaluation = _Identity(
        policies.evaluation.user,
        policies.evaluation.group,
        policies.evaluation.uid,
        policies.evaluation.gid,
    )
    checked = 0

    for path in paths.secret_paths:
        metadata = _resolve_metadata(path, stat_resolver, expected="secret")
        checked += 1
        if _access_bits(metadata, prediction) or _access_bits(metadata, evaluation):
            raise IsolationPolicyError(
                f"secret path must be inaccessible to prediction and evaluation: {path}"
            )

    gold = _resolve_metadata(paths.evaluator_gold_path, stat_resolver, expected="gold")
    checked += 1
    _require_regular_file(gold, paths.evaluator_gold_path, "evaluator gold")
    if _can_read(gold, prediction):
        raise IsolationPolicyError(
            f"gold must not be readable by prediction identity: {paths.evaluator_gold_path}"
        )
    if not _can_read(gold, evaluation):
        raise IsolationPolicyError(
            f"gold must be readable by evaluation identity: {paths.evaluator_gold_path}"
        )
    if _can_write(gold, evaluation):
        raise IsolationPolicyError(
            f"gold must be read-only to evaluation identity: {paths.evaluator_gold_path}"
        )
    _require_expected_owner(gold, evaluation, paths.evaluator_gold_path, "gold")

    for path in paths.prediction_inputs:
        metadata = _resolve_metadata(path, stat_resolver, expected="prediction input")
        checked += 1
        _validate_input(metadata, path, prediction, evaluation, "prediction")

    for path in paths.evaluation_inputs:
        metadata = _resolve_metadata(path, stat_resolver, expected="evaluation input")
        checked += 1
        _validate_input(metadata, path, evaluation, prediction, "evaluation")

    if paths.prediction_output_dir == paths.evaluation_output_dir:
        raise IsolationPolicyError("prediction and evaluation output directories must be distinct")
    prediction_output = _resolve_metadata(
        paths.prediction_output_dir,
        stat_resolver,
        expected="prediction output",
    )
    checked += 1
    _validate_output_dir(
        prediction_output,
        paths.prediction_output_dir,
        prediction,
        evaluation,
        "prediction",
    )
    evaluation_output = _resolve_metadata(
        paths.evaluation_output_dir,
        stat_resolver,
        expected="evaluation output",
    )
    checked += 1
    _validate_output_dir(
        evaluation_output,
        paths.evaluation_output_dir,
        evaluation,
        prediction,
        "evaluation",
    )

    return HotpotQAIsolationPreflight(
        ok=True,
        policy_sha256=policies.identity_sha256(),
        checked_paths=checked,
    )


def _normalize_local_gateway_url(raw_url: str) -> str:
    try:
        parsed = urlsplit(raw_url)
        port = parsed.port
    except ValueError as exc:
        raise IsolationPolicyError("provider gateway must use a valid 127.0.0.1 URL") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port is None
    ):
        raise IsolationPolicyError(
            "provider gateway must be an http(s) URL on exactly 127.0.0.1 with an explicit port"
        )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))


def _validate_safe_environment_allowlist(names: Sequence[str]) -> None:
    for name in names:
        if not name or not name.replace("_", "").isalnum() or name.upper() != name:
            raise IsolationPolicyError(f"invalid environment allowlist name: {name!r}")
        if _looks_like_credential(name) or name.startswith(("CPA_", "GETINFO_CPA_")):
            raise IsolationPolicyError(f"credential variable cannot be allowlisted: {name}")


def _looks_like_credential(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in _CREDENTIAL_MARKERS)


def _validate_production_binary(path: Path, resolver: MetadataResolver) -> Path:
    normalized = Path(path)
    if not normalized.is_absolute():
        raise IsolationPolicyError(f"production binary path must be absolute: {normalized}")
    try:
        metadata = resolver(normalized)
    except (KeyError, OSError) as exc:
        raise IsolationPolicyError(f"production binary is unavailable: {normalized}") from exc
    if stat.S_ISLNK(metadata.st_mode):
        raise IsolationPolicyError(f"production binary must not be a symlink: {normalized}")
    if not stat.S_ISREG(metadata.st_mode):
        raise IsolationPolicyError(f"production binary must be a regular file: {normalized}")
    if metadata.st_uid != 0:
        raise IsolationPolicyError(f"production binary must be root-owned: {normalized}")
    if not metadata.st_mode & 0o111:
        raise IsolationPolicyError(f"production binary must be executable: {normalized}")
    if metadata.st_mode & 0o022:
        raise IsolationPolicyError(
            f"production binary must not be group/other writable: {normalized}"
        )
    return normalized


def _validate_production_readable_file(
    path: Path,
    resolver: MetadataResolver,
    *,
    label: str,
) -> Path:
    normalized = Path(path)
    if not normalized.is_absolute():
        raise IsolationPolicyError(f"{label} path must be absolute: {normalized}")
    try:
        metadata = resolver(normalized)
    except (KeyError, OSError) as exc:
        raise IsolationPolicyError(f"{label} is unavailable: {normalized}") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise IsolationPolicyError(f"{label} must be a regular non-symlink file")
    mode = stat.S_IMODE(metadata.st_mode)
    if metadata.st_uid != 0 or mode & 0o022 or not mode & 0o004:
        raise IsolationPolicyError(
            f"{label} must be root-owned, worker-readable, and not group/other writable"
        )
    return normalized


def _validate_worker_pythonpath(
    paths: Sequence[Path],
    resolver: MetadataResolver,
) -> tuple[Path, ...]:
    normalized: list[Path] = []
    for raw_path in paths:
        path = Path(raw_path)
        if not path.is_absolute() or os.pathsep in str(path):
            raise IsolationPolicyError(
                f"worker PYTHONPATH must be an unambiguous absolute path: {path}"
            )
        try:
            metadata = resolver(path)
        except (KeyError, OSError) as exc:
            raise IsolationPolicyError(
                f"worker PYTHONPATH is unavailable: {path}"
            ) from exc
        if stat.S_ISLNK(metadata.st_mode):
            raise IsolationPolicyError(
                f"worker PYTHONPATH must not be a symlink: {path}"
            )
        if not stat.S_ISDIR(metadata.st_mode):
            raise IsolationPolicyError(
                f"worker PYTHONPATH must be a directory: {path}"
            )
        if metadata.st_uid != 0:
            raise IsolationPolicyError(
                f"worker PYTHONPATH must be root-owned: {path}"
            )
        if stat.S_IMODE(metadata.st_mode) & 0o022:
            raise IsolationPolicyError(
                f"worker PYTHONPATH must not be group/other writable: {path}"
            )
        normalized.append(path)
    if len(set(normalized)) != len(normalized):
        raise IsolationPolicyError("worker PYTHONPATH entries must be unique")
    return tuple(normalized)


def _resolve_identity(
    user: str,
    group: str,
    passwd_resolver: PasswdResolver,
    group_resolver: GroupResolver,
) -> _Identity:
    try:
        passwd_entry = passwd_resolver(user)
        group_entry = group_resolver(group)
    except (KeyError, OSError) as exc:
        raise IsolationPolicyError(
            f"required execution identity is unavailable: {user}:{group}"
        ) from exc
    if passwd_entry.pw_name != user or group_entry.gr_name != group:
        raise IsolationPolicyError(f"identity resolver mismatch for {user}:{group}")
    uid = int(passwd_entry.pw_uid)
    gid = int(group_entry.gr_gid)
    if uid == 0:
        raise IsolationPolicyError(f"execution identity {user} resolves to forbidden uid 0")
    if gid == 0:
        raise IsolationPolicyError(f"execution identity {group} resolves to forbidden gid 0")
    if int(passwd_entry.pw_gid) != gid:
        raise IsolationPolicyError(f"dedicated primary group mismatch for {user}:{group}")
    return _Identity(user=user, group=group, uid=uid, gid=gid)


def _validate_command(command: Sequence[str]) -> tuple[str, ...]:
    if not command:
        raise IsolationPolicyError("worker command must not be empty")
    normalized = tuple(command)
    if any(not isinstance(item, str) or not item or "\x00" in item for item in normalized):
        raise IsolationPolicyError("worker command contains an invalid argv item")
    if not Path(normalized[0]).is_absolute():
        raise IsolationPolicyError("worker executable path must be absolute")
    return normalized


def _resolve_metadata(path: Path, resolver: MetadataResolver, *, expected: str) -> Any:
    normalized = Path(path)
    if not normalized.is_absolute():
        raise IsolationPolicyError(f"{expected} path must be absolute: {normalized}")
    try:
        metadata = resolver(normalized)
    except (KeyError, OSError) as exc:
        raise IsolationPolicyError(f"{expected} path is unavailable: {normalized}") from exc
    if stat.S_ISLNK(metadata.st_mode):
        raise IsolationPolicyError(f"{expected} path must not be a symlink: {normalized}")
    return metadata


def _require_regular_file(metadata: Any, path: Path, label: str) -> None:
    if not stat.S_ISREG(metadata.st_mode):
        raise IsolationPolicyError(f"{label} must be a regular file: {path}")


def _access_bits(metadata: Any, identity: _Identity) -> int:
    mode = stat.S_IMODE(metadata.st_mode)
    if metadata.st_uid == identity.uid:
        return (mode >> 6) & 0o7
    if metadata.st_gid == identity.gid:
        return (mode >> 3) & 0o7
    return mode & 0o7


def _can_read(metadata: Any, identity: _Identity) -> bool:
    return bool(_access_bits(metadata, identity) & 0o4)


def _can_write(metadata: Any, identity: _Identity) -> bool:
    return bool(_access_bits(metadata, identity) & 0o2)


def _can_execute(metadata: Any, identity: _Identity) -> bool:
    return bool(_access_bits(metadata, identity) & 0o1)


def _require_expected_owner(
    metadata: Any,
    identity: _Identity,
    path: Path,
    label: str,
) -> None:
    if metadata.st_uid not in {0, identity.uid} or metadata.st_gid not in {0, identity.gid}:
        raise IsolationPolicyError(f"{label} has inappropriate ownership: {path}")


def _validate_input(
    metadata: Any,
    path: Path,
    intended: _Identity,
    other: _Identity,
    label: str,
) -> None:
    _require_regular_file(metadata, path, f"{label} input")
    _require_expected_owner(metadata, intended, path, f"{label} input")
    if not _can_read(metadata, intended):
        raise IsolationPolicyError(f"{label} input must be readable: {path}")
    if _can_write(metadata, intended) or _can_write(metadata, other):
        raise IsolationPolicyError(f"{label} input must not be writable by workers: {path}")
    if stat.S_IMODE(metadata.st_mode) & 0o002:
        raise IsolationPolicyError(f"{label} input must not be world-writable: {path}")


def _validate_output_dir(
    metadata: Any,
    path: Path,
    intended: _Identity,
    other: _Identity,
    label: str,
) -> None:
    if not stat.S_ISDIR(metadata.st_mode):
        raise IsolationPolicyError(f"{label} output must be a directory: {path}")
    if metadata.st_uid != intended.uid or metadata.st_gid != intended.gid:
        raise IsolationPolicyError(
            f"{label} output must be owned by its dedicated identity: {path}"
        )
    if not _can_write(metadata, intended) or not _can_execute(metadata, intended):
        raise IsolationPolicyError(f"{label} output must be writable and traversable: {path}")
    if _can_write(metadata, other) or stat.S_IMODE(metadata.st_mode) & 0o077:
        raise IsolationPolicyError(
            f"{label} output must be private to its dedicated identity: {path}"
        )


__all__ = [
    "HotpotQAExecutionPolicy",
    "HotpotQAIsolationConfig",
    "HotpotQAIsolationPaths",
    "HotpotQAIsolationPolicies",
    "HotpotQAIsolationPreflight",
    "IsolationPolicyError",
    "build_hotpotqa_isolation_policies",
    "preflight_hotpotqa_isolation",
]
