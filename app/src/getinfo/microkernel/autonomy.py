from __future__ import annotations

import ipaddress
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from math import isfinite
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from getinfo.microkernel.models import AutonomyLease, LeaseState
from getinfo.microkernel.repository import (
    LeaseAttenuationConflict,
    LeaseNotFound,
    SQLMicrokernelRepository,
)
from getinfo.utils import utc_now


class Capability(StrEnum):
    NETWORK_SEARCH = "network.search"
    NETWORK_FETCH = "network.fetch"
    BROWSER_PUBLIC = "browser.public"
    WORKSPACE_READ = "workspace.read"
    WORKSPACE_WRITE = "workspace.write"
    CODE_EXECUTE = "code.execute"
    EXPERIMENT_EXECUTE = "experiment.execute"
    SERVICE_RESTART_ALLOWLISTED = "service.restart.allowlisted"
    SOURCE_CANDIDATE_WRITE = "source.candidate.write"
    ARTIFACT_PUBLISH_PRIVATE = "artifact.publish.private"
    SYSTEM_PATCH_STAGING = "system.patch.staging"
    SYSTEM_ROLLBACK = "system.rollback"
    WORKFLOW_SPAWN = "workflow.spawn"
    CONTEXT_REQUEST = "context.request"
    SECRET_EXPORT = "secret.export"
    DATABASE_DESTRUCTIVE = "database.destructive"
    CLOUD_PROVISION_PAID = "cloud.provision.paid"
    PUBLIC_PUBLISH = "public.publish"
    EVIDENCE_DELETE_IMMUTABLE = "evidence.delete.immutable"
    PRODUCTION_DEPLOY_IRREVERSIBLE = "production.deploy.irreversible"


FRONTIER_CAPABILITIES = frozenset(
    {
        Capability.NETWORK_SEARCH,
        Capability.NETWORK_FETCH,
        Capability.BROWSER_PUBLIC,
        Capability.WORKSPACE_READ,
        Capability.WORKSPACE_WRITE,
        Capability.CODE_EXECUTE,
        Capability.EXPERIMENT_EXECUTE,
        Capability.SERVICE_RESTART_ALLOWLISTED,
        Capability.SOURCE_CANDIDATE_WRITE,
        Capability.ARTIFACT_PUBLISH_PRIVATE,
        Capability.SYSTEM_PATCH_STAGING,
        Capability.SYSTEM_ROLLBACK,
        Capability.WORKFLOW_SPAWN,
        Capability.CONTEXT_REQUEST,
    }
)
BREAK_GLASS_CAPABILITIES = frozenset(set(Capability) - FRONTIER_CAPABILITIES)


@dataclass(frozen=True)
class AutonomyProfile:
    name: str
    capabilities: frozenset[Capability]
    public_side_effects: bool


FRONTIER_AUTONOMY = AutonomyProfile(
    name="frontier_autonomy",
    capabilities=FRONTIER_CAPABILITIES,
    public_side_effects=False,
)


@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    reason: str
    capability: Capability | None


class PrivilegeAmplificationError(ValueError):
    pass


_USAGE_KEYS = ("model_cost_usd", "compute_cost_usd", "wall_seconds")
_ROLLBACK_REQUIRED = frozenset(
    {
        Capability.WORKSPACE_WRITE,
        Capability.CODE_EXECUTE,
        Capability.EXPERIMENT_EXECUTE,
        Capability.SERVICE_RESTART_ALLOWLISTED,
        Capability.SYSTEM_PATCH_STAGING,
        Capability.SYSTEM_ROLLBACK,
    }
)
_PATH_SCOPED = frozenset(
    {
        Capability.WORKSPACE_READ,
        Capability.WORKSPACE_WRITE,
        Capability.CODE_EXECUTE,
        Capability.EXPERIMENT_EXECUTE,
        Capability.SYSTEM_PATCH_STAGING,
        Capability.SYSTEM_ROLLBACK,
    }
)
_NETWORK_SCOPED = frozenset(
    {
        Capability.NETWORK_SEARCH,
        Capability.NETWORK_FETCH,
        Capability.BROWSER_PUBLIC,
    }
)


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a nonempty ISO 8601 string")
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(UTC)


def _timestamp_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _finite_nonnegative(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite nonnegative number")
    numeric = float(value)
    if not isfinite(numeric) or numeric < 0.0:
        raise ValueError(f"{name} must be a finite nonnegative number")
    return numeric


def _positive_wall_seconds(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("max_wall_seconds must be a positive integer")
    return value


def _requested_wall_seconds(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("wall_seconds must be a nonnegative integer")
    return value


def _unique_strings(name: str, values: Iterable[str], *, required: bool = False) -> tuple[str, ...]:
    if isinstance(values, str):
        raise ValueError(f"{name} must be a sequence of strings")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must contain nonempty strings")
        if value not in result:
            result.append(value)
    if required and not result:
        raise ValueError(f"{name} must not be empty")
    return tuple(result)


def _canonical_path(value: str) -> str:
    try:
        return str(Path(value).expanduser().resolve(strict=False))
    except (OSError, RuntimeError) as exc:
        raise ValueError("invalid_path") from exc


def _path_is_contained(target: str, root: str) -> bool:
    target_path = Path(_canonical_path(target))
    root_path = Path(_canonical_path(root))
    return target_path == root_path or target_path.is_relative_to(root_path)


def _canonical_paths(values: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    for value in _unique_strings("allowed_paths", values):
        canonical = _canonical_path(value)
        if canonical not in result:
            result.append(canonical)
    return tuple(result)


def _network_origin(value: str) -> tuple[str, str, int]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("network scope must be nonempty")
    candidate = value if "://" in value else f"https://{value}"
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("network scope is invalid") from exc
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("network scope must not include userinfo")
    host = parsed.hostname
    if host is None:
        raise ValueError("network scope hostname is invalid")
    try:
        normalized_host = host.encode("idna").decode("ascii").rstrip(".").lower()
    except UnicodeError as exc:
        raise ValueError("network scope hostname is invalid") from exc
    scheme = parsed.scheme.lower()
    default_ports = {"http": 80, "https": 443, "ftp": 21}
    effective_port = port or default_ports.get(scheme)
    if not scheme or effective_port is None or effective_port < 1 or effective_port > 65535:
        raise ValueError("network scope scheme or port is invalid")
    return scheme, normalized_host, effective_port


def _network_scope_contains(target: str, scope: str) -> bool:
    target_scheme, target_host, target_port = _network_origin(target)
    scope_scheme, scope_host, scope_port = _network_origin(scope)
    if target_scheme != scope_scheme or target_port != scope_port:
        return False
    if target_host == scope_host:
        return True
    try:
        ipaddress.ip_address(scope_host)
    except ValueError:
        return target_host.endswith(f".{scope_host}")
    return False


def _canonical_network_scopes(values: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    for value in _unique_strings("allowed_network_scopes", values):
        scheme, host, port = _network_origin(value)
        display_host = f"[{host}]" if ":" in host else host
        canonical = f"{scheme}://{display_host}:{port}"
        if canonical not in result:
            result.append(canonical)
    return tuple(result)


def _capabilities(values: Iterable[Capability | str]) -> tuple[Capability, ...]:
    if isinstance(values, (str, Capability)):
        values = (values,)
    result: list[Capability] = []
    for value in values:
        try:
            capability = value if isinstance(value, Capability) else Capability(value)
        except (TypeError, ValueError) as exc:
            raise PrivilegeAmplificationError("privilege_amplification") from exc
        if capability not in result:
            result.append(capability)
    if not result:
        raise ValueError("capabilities must not be empty")
    return tuple(result)


def _usage(lease: AutonomyLease) -> dict[str, float]:
    raw_usage = lease.raw.get("usage")
    if not isinstance(raw_usage, Mapping) or set(raw_usage) != set(_USAGE_KEYS):
        raise ValueError("lease_usage_missing")
    usage = {
        name: _finite_nonnegative(name, raw_usage[name]) for name in _USAGE_KEYS
    }
    if not isinstance(raw_usage["wall_seconds"], int) or isinstance(
        raw_usage["wall_seconds"], bool
    ):
        raise ValueError("lease_usage_invalid")
    for bucket_name in ("reservations", "child_delegations"):
        bucket = lease.raw.get(bucket_name, {})
        if not isinstance(bucket, Mapping):
            raise ValueError("lease_usage_invalid")
        for allocation in bucket.values():
            if not isinstance(allocation, Mapping):
                raise ValueError("lease_usage_invalid")
            for name in _USAGE_KEYS:
                usage[name] += _finite_nonnegative(name, allocation.get(name))
    return usage


def _remaining(lease: AutonomyLease) -> dict[str, float]:
    usage = _usage(lease)
    return {
        "model_cost_usd": max(0.0, lease.max_model_cost_usd - usage["model_cost_usd"]),
        "compute_cost_usd": max(
            0.0, lease.max_compute_cost_usd - usage["compute_cost_usd"]
        ),
        "wall_seconds": max(0.0, lease.max_wall_seconds - usage["wall_seconds"]),
    }


class LeaseBroker:
    def __init__(
        self,
        repository: SQLMicrokernelRepository,
        *,
        allowed_paths: Iterable[str] = (),
        allowed_services: Iterable[str] = (),
        allowed_network_scopes: Iterable[str] = (),
        privacy_scopes: Iterable[str] = ("public",),
        now: Callable[[], str] = utc_now,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self.repository = repository
        self.allowed_paths = _canonical_paths(allowed_paths)
        self.allowed_services = _unique_strings("allowed_services", allowed_services)
        self.allowed_network_scopes = _canonical_network_scopes(
            allowed_network_scopes
        )
        self.privacy_scopes = _unique_strings(
            "privacy_scopes", privacy_scopes, required=True
        )
        self.now = now
        self.id_factory = id_factory or (lambda: f"lease_{uuid.uuid4().hex}")

    @staticmethod
    def _reject_amplification(condition: bool) -> None:
        if condition:
            raise PrivilegeAmplificationError("privilege_amplification")

    def issue_frontier_lease(
        self,
        *,
        principal: str,
        purpose: str,
        dossier_ids: Iterable[str],
        rollback_anchor: str | None,
        max_model_cost_usd: float,
        max_compute_cost_usd: float,
        max_wall_seconds: int,
        expires_at: str | None = None,
        capabilities: Iterable[Capability | str] | None = None,
        allowed_paths: Iterable[str] | None = None,
        allowed_services: Iterable[str] | None = None,
        allowed_network_scopes: Iterable[str] | None = None,
        privacy_scopes: Iterable[str] | None = None,
    ) -> AutonomyLease:
        selected_capabilities = _capabilities(
            capabilities
            if capabilities is not None
            else tuple(item for item in Capability if item in FRONTIER_CAPABILITIES)
        )
        if any(item in BREAK_GLASS_CAPABILITIES for item in selected_capabilities):
            raise PrivilegeAmplificationError("break_glass_required")
        self._reject_amplification(
            any(item not in FRONTIER_AUTONOMY.capabilities for item in selected_capabilities)
        )
        if (
            any(item in _ROLLBACK_REQUIRED for item in selected_capabilities)
            and rollback_anchor is None
        ):
            raise PrivilegeAmplificationError("rollback_anchor_required")

        paths = _canonical_paths(
            self.allowed_paths if allowed_paths is None else allowed_paths
        )
        self._reject_amplification(
            any(
                not any(_path_is_contained(path, root) for root in self.allowed_paths)
                for path in paths
            )
        )
        services = _unique_strings(
            "allowed_services",
            self.allowed_services if allowed_services is None else allowed_services,
        )
        self._reject_amplification(
            any(service not in self.allowed_services for service in services)
        )
        network_scopes = _canonical_network_scopes(
            self.allowed_network_scopes
            if allowed_network_scopes is None
            else allowed_network_scopes
        )
        self._reject_amplification(
            any(
                not any(
                    _network_scope_contains(scope, parent_scope)
                    for parent_scope in self.allowed_network_scopes
                )
                for scope in network_scopes
            )
        )
        selected_privacy = _unique_strings(
            "privacy_scopes",
            self.privacy_scopes if privacy_scopes is None else privacy_scopes,
            required=True,
        )
        self._reject_amplification(
            any(scope not in self.privacy_scopes for scope in selected_privacy)
        )

        wall_limit = _positive_wall_seconds(max_wall_seconds)
        issued = _timestamp(self.now())
        bounded_expiry = issued + timedelta(seconds=wall_limit)
        if expires_at is not None:
            requested_expiry = _timestamp(expires_at)
            if requested_expiry <= issued:
                raise ValueError("expires_at must be after issued_at")
            bounded_expiry = min(bounded_expiry, requested_expiry)
        lease = AutonomyLease(
            id=self.id_factory(),
            principal=principal,
            purpose=purpose,
            state=LeaseState.ACTIVE,
            dossier_ids=_unique_strings("dossier_ids", dossier_ids, required=True),
            allowed_capabilities=tuple(item.value for item in selected_capabilities),
            allowed_paths=paths,
            allowed_services=services,
            allowed_network_scopes=network_scopes,
            privacy_scopes=selected_privacy,
            max_model_cost_usd=_finite_nonnegative(
                "max_model_cost_usd", max_model_cost_usd
            ),
            max_compute_cost_usd=_finite_nonnegative(
                "max_compute_cost_usd", max_compute_cost_usd
            ),
            max_wall_seconds=wall_limit,
            rollback_anchor=rollback_anchor,
            public_side_effects=False,
            issued_at=_timestamp_text(issued),
            expires_at=_timestamp_text(bounded_expiry),
            raw={
                "child_delegations": {},
                "profile": FRONTIER_AUTONOMY.name,
                "reservations": {},
                "usage": {
                    "model_cost_usd": 0.0,
                    "compute_cost_usd": 0.0,
                    "wall_seconds": 0,
                },
            },
        )
        return self.repository.create_lease(lease)

    def authorize(
        self,
        lease: AutonomyLease,
        *,
        capability: Capability | str,
        dossier_id: str,
        target: str | None = None,
        service: str | None = None,
        network_target: str | None = None,
        privacy_scope: str = "public",
        public_side_effect: bool = False,
        model_cost_usd: float = 0.0,
        compute_cost_usd: float = 0.0,
        wall_seconds: int = 0,
    ) -> AuthorizationDecision:
        try:
            lease = self.repository.get_lease(lease.id)
        except LeaseNotFound:
            return AuthorizationDecision(False, "lease_not_found", None)
        try:
            requested_capability = (
                capability if isinstance(capability, Capability) else Capability(capability)
            )
        except (TypeError, ValueError):
            return AuthorizationDecision(False, "unknown_capability", None)
        if requested_capability in BREAK_GLASS_CAPABILITIES:
            return AuthorizationDecision(
                False, "break_glass_required", requested_capability
            )
        if requested_capability.value not in lease.allowed_capabilities:
            return AuthorizationDecision(
                False, "capability_outside_lease", requested_capability
            )
        if lease.state is not LeaseState.ACTIVE:
            return AuthorizationDecision(
                False, f"lease_{lease.state.value}", requested_capability
            )
        if _timestamp(lease.expires_at) <= _timestamp(self.now()):
            return AuthorizationDecision(False, "lease_expired", requested_capability)
        if dossier_id not in lease.dossier_ids:
            return AuthorizationDecision(
                False, "dossier_outside_lease", requested_capability
            )
        if privacy_scope not in lease.privacy_scopes:
            return AuthorizationDecision(
                False, "privacy_outside_lease", requested_capability
            )
        if public_side_effect and not lease.public_side_effects:
            return AuthorizationDecision(
                False, "public_side_effect_forbidden", requested_capability
            )
        if requested_capability in _ROLLBACK_REQUIRED and lease.rollback_anchor is None:
            return AuthorizationDecision(
                False, "rollback_anchor_required", requested_capability
            )
        if requested_capability in _PATH_SCOPED:
            if target is None or not any(
                _path_is_contained(target, root) for root in lease.allowed_paths
            ):
                return AuthorizationDecision(
                    False, "target_outside_lease", requested_capability
                )
        if requested_capability is Capability.SERVICE_RESTART_ALLOWLISTED:
            if service is None or service not in lease.allowed_services:
                return AuthorizationDecision(
                    False, "service_outside_lease", requested_capability
                )
        if requested_capability in _NETWORK_SCOPED:
            if network_target is None or not any(
                _network_scope_contains(network_target, scope)
                for scope in lease.allowed_network_scopes
            ):
                return AuthorizationDecision(
                    False, "hostname_outside_lease", requested_capability
                )

        requested = {
            "model_cost_usd": _finite_nonnegative(
                "model_cost_usd", model_cost_usd
            ),
            "compute_cost_usd": _finite_nonnegative(
                "compute_cost_usd", compute_cost_usd
            ),
            "wall_seconds": float(_requested_wall_seconds(wall_seconds)),
        }
        try:
            remaining = _remaining(lease)
        except ValueError as exc:
            return AuthorizationDecision(False, str(exc), requested_capability)
        for name in _USAGE_KEYS:
            if requested[name] > remaining[name]:
                return AuthorizationDecision(
                    False, f"budget_exhausted:{name}", requested_capability
                )
        return AuthorizationDecision(True, "authorized", requested_capability)

    def derive_child_lease(
        self,
        parent: AutonomyLease,
        *,
        principal: str,
        purpose: str,
        capabilities: Iterable[Capability | str],
        dossier_ids: Iterable[str],
        allowed_paths: Iterable[str],
        allowed_services: Iterable[str],
        allowed_network_scopes: Iterable[str],
        privacy_scopes: Iterable[str],
        max_model_cost_usd: float,
        max_compute_cost_usd: float,
        max_wall_seconds: int,
        expires_at: str,
        rollback_anchor: str | None = None,
        public_side_effects: bool = False,
    ) -> AutonomyLease:
        parent = self.repository.get_lease(parent.id)
        if parent.state is not LeaseState.ACTIVE or _timestamp(parent.expires_at) <= _timestamp(
            self.now()
        ):
            raise PrivilegeAmplificationError("privilege_amplification")
        selected_capabilities = _capabilities(capabilities)
        self._reject_amplification(
            any(
                item in BREAK_GLASS_CAPABILITIES
                or item.value not in parent.allowed_capabilities
                for item in selected_capabilities
            )
        )
        if any(item in _ROLLBACK_REQUIRED for item in selected_capabilities):
            if rollback_anchor is None or rollback_anchor != parent.rollback_anchor:
                raise PrivilegeAmplificationError("rollback_anchor_required")
        selected_dossiers = _unique_strings("dossier_ids", dossier_ids, required=True)
        self._reject_amplification(
            any(item not in parent.dossier_ids for item in selected_dossiers)
        )
        paths = _canonical_paths(allowed_paths)
        self._reject_amplification(
            any(
                not any(_path_is_contained(path, root) for root in parent.allowed_paths)
                for path in paths
            )
        )
        services = _unique_strings("allowed_services", allowed_services)
        self._reject_amplification(
            any(item not in parent.allowed_services for item in services)
        )
        network_scopes = _canonical_network_scopes(allowed_network_scopes)
        self._reject_amplification(
            any(
                not any(
                    _network_scope_contains(scope, parent_scope)
                    for parent_scope in parent.allowed_network_scopes
                )
                for scope in network_scopes
            )
        )
        selected_privacy = _unique_strings(
            "privacy_scopes", privacy_scopes, required=True
        )
        self._reject_amplification(
            any(item not in parent.privacy_scopes for item in selected_privacy)
        )
        self._reject_amplification(public_side_effects and not parent.public_side_effects)

        remaining = _remaining(parent)
        model_limit = _finite_nonnegative("max_model_cost_usd", max_model_cost_usd)
        compute_limit = _finite_nonnegative(
            "max_compute_cost_usd", max_compute_cost_usd
        )
        wall_limit = _positive_wall_seconds(max_wall_seconds)
        self._reject_amplification(model_limit > remaining["model_cost_usd"])
        self._reject_amplification(compute_limit > remaining["compute_cost_usd"])
        self._reject_amplification(wall_limit > remaining["wall_seconds"])

        issued = _timestamp(self.now())
        requested_expiry = _timestamp(expires_at)
        self._reject_amplification(requested_expiry > _timestamp(parent.expires_at))
        if requested_expiry <= issued:
            raise ValueError("expires_at must be after issued_at")
        bounded_expiry = min(requested_expiry, issued + timedelta(seconds=wall_limit))
        child = AutonomyLease(
            id=self.id_factory(),
            principal=principal,
            purpose=purpose,
            state=LeaseState.ACTIVE,
            dossier_ids=selected_dossiers,
            allowed_capabilities=tuple(item.value for item in selected_capabilities),
            allowed_paths=paths,
            allowed_services=services,
            allowed_network_scopes=network_scopes,
            privacy_scopes=selected_privacy,
            max_model_cost_usd=model_limit,
            max_compute_cost_usd=compute_limit,
            max_wall_seconds=wall_limit,
            rollback_anchor=rollback_anchor,
            public_side_effects=public_side_effects,
            parent_lease_id=parent.id,
            issued_at=_timestamp_text(issued),
            expires_at=_timestamp_text(bounded_expiry),
            raw={
                "child_delegations": {},
                "profile": FRONTIER_AUTONOMY.name,
                "reservations": {},
                "usage": {
                    "model_cost_usd": 0.0,
                    "compute_cost_usd": 0.0,
                    "wall_seconds": 0,
                },
            },
        )
        try:
            return self.repository.create_child_lease(child)
        except LeaseAttenuationConflict as exc:
            raise PrivilegeAmplificationError("privilege_amplification") from exc


__all__ = [
    "AuthorizationDecision",
    "AutonomyProfile",
    "BREAK_GLASS_CAPABILITIES",
    "Capability",
    "FRONTIER_AUTONOMY",
    "FRONTIER_CAPABILITIES",
    "LeaseBroker",
    "PrivilegeAmplificationError",
]
