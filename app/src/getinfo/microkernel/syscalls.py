"""Stage A governed syscall substrate.

Python bootstrap and registered in-memory handlers are part of the trusted computing
base. Untrusted workers receive no repository, integrity authority, raw socket, DB
credential, or handler-registration API. Real external authority requires the
broker-owned isolated executor planned for Stage C and fails closed here.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import ceil, isfinite
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from getinfo.microkernel.autonomy import Capability, LeaseBroker
from getinfo.microkernel.models import ProcessState, freeze_json, to_plain_json
from getinfo.microkernel.repository import (
    LeaseNotFound,
    ProcessNotFound,
    SQLMicrokernelRepository,
)
from getinfo.utils import utc_now


class SyscallError(RuntimeError):
    pass


class SyscallPolicyError(SyscallError):
    pass


class SyscallRecoveryRequired(SyscallError):
    pass


class SyscallOutcomePersistenceError(SyscallRecoveryRequired):
    """The external outcome is unknown and its durable blocker could not be written."""


class SyscallRegistrationError(SyscallError):
    pass


class SyscallIdempotencyConflict(SyscallError):
    pass


class SyscallInFlightError(SyscallError):
    pass


class SyscallAmbiguousOutcome(SyscallError):
    """The driver may have produced an external side effect; reconciliation is required."""


class SyscallDeterministicFailure(SyscallError):
    """A typed pre-dispatch failure; handler-raised instances remain ambiguous."""

    def __init__(self, error_type: str = "DriverRejected") -> None:
        if not isinstance(error_type, str) or not error_type.isidentifier():
            raise ValueError("error_type must be a safe identifier")
        self.error_type = error_type
        super().__init__(error_type)


_SENSITIVE_KEY_PARTS = frozenset(
    {
        "access_key",
        "api_key",
        "authorization",
        "cookie",
        "credential",
        "client_secret",
        "password",
        "private_key",
        "refresh_token",
        "secret",
        "session_token",
        "token",
    }
)
_SENSITIVE_QUERY_KEY_PARTS = _SENSITIVE_KEY_PARTS.union(
    {"auth", "key", "sig", "signature"}
)
_URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_AUTHORIZATION_PATTERN = re.compile(
    r"(?i)\b(authorization\s*[:=]\s*)(?:bearer|basic)\s+[^\s,;]+"
)
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
_KNOWN_TOKEN_PATTERN = re.compile(
    r"(?i)\b(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9_]{8,}|"
    r"xox[aboprs]-[A-Za-z0-9-]{8,}|AIza[A-Za-z0-9_-]{20,}|"
    r"AKIA[0-9A-Z]{16})"
)
_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|session[_-]?token|"
    r"password|secret|authorization)\s*([:=])\s*([^\s&,;]+)"
)
_TARGET_ALIASES = frozenset(
    {"hostname", "network_target", "path", "service", "target", "url"}
)


class TargetKind(StrEnum):
    NETWORK = "network"
    PATH = "path"
    SERVICE = "service"
    NONE = "none"


_SCHEME_IDENTIFIER = re.compile(r"\A[a-z][a-z0-9+.-]{0,31}\Z")


@dataclass(frozen=True)
class NetworkTarget:
    """A validated target candidate for the future Stage C isolated connector."""

    scheme: str
    host: str
    port: int
    path: str
    query: str
    approved_ips: tuple[str, ...]

    def __post_init__(self) -> None:
        if _SCHEME_IDENTIFIER.fullmatch(self.scheme) is None:
            raise ValueError("network target scheme is invalid")
        if not isinstance(self.host, str) or not self.host:
            raise ValueError("network target host must be nonempty")
        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise ValueError("network target port must be an integer")
        if self.port < 1 or self.port > 65535:
            raise ValueError("network target port must be in 1..65535")
        canonical_ips: list[str] = []
        for raw_ip in self.approved_ips:
            try:
                canonical_ip = ipaddress.ip_address(raw_ip).compressed
            except ValueError as exc:
                raise ValueError("approved_ips must contain IP addresses") from exc
            if canonical_ip not in canonical_ips:
                canonical_ips.append(canonical_ip)
        if not canonical_ips:
            raise ValueError("network target requires approved_ips")
        object.__setattr__(self, "approved_ips", tuple(canonical_ips))

    @property
    def canonical_url(self) -> str:
        display_host = f"[{self.host}]" if ":" in self.host else self.host
        return urlunsplit(
            (
                self.scheme,
                f"{display_host}:{self.port}",
                self.path or "/",
                self.query,
                "",
            )
        )

    @property
    def sha256(self) -> str:
        payload = {
            "approved_ips": self.approved_ips,
            "host": self.host,
            "path": self.path or "/",
            "port": self.port,
            "query": self.query,
            "scheme": self.scheme,
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class NormalizedSyscallArguments:
    values: Mapping[str, Any]
    target_kind: TargetKind
    canonical_target: str | None
    network_target: NetworkTarget | None = None
    privacy_scope: str = "public"
    public_side_effect: bool = False

    def __post_init__(self) -> None:
        frozen = freeze_json(self.values)
        if not isinstance(frozen, Mapping):
            raise TypeError("normalized arguments must be a JSON object")
        object.__setattr__(self, "values", frozen)
        if self.target_kind is TargetKind.NETWORK:
            if not isinstance(self.network_target, NetworkTarget):
                raise TypeError("network target arguments require NetworkTarget")
        elif self.network_target is not None:
            raise TypeError("non-network arguments cannot contain NetworkTarget")


@dataclass(frozen=True)
class DriverExecutionContext:
    request_id: str
    deadline_monotonic: float
    cancel_event: threading.Event
    network_target: NetworkTarget | None = None
    monotonic: Callable[[], float] = time.monotonic

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.deadline_monotonic - self.monotonic())

    def raise_if_cancelled(self) -> None:
        if self.cancelled or self.remaining_seconds <= 0.0:
            raise SyscallAmbiguousOutcome("deadline_exceeded")


class SyscallArgumentSchema:
    def normalize(self, arguments: Mapping[str, Any]) -> NormalizedSyscallArguments:
        raise NotImplementedError


def _default_resolver(hostname: str, port: int) -> tuple[str, ...]:
    try:
        records = socket.getaddrinfo(
            hostname,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise SyscallPolicyError("network_resolution_failed") from exc
    return tuple(dict.fromkeys(str(record[4][0]) for record in records))


def _validated_ip(
    value: str,
    *,
    allowed_ip_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise SyscallPolicyError("network_resolution_invalid") from exc
    if (
        address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
    ):
        raise SyscallPolicyError("network_address_forbidden")
    explicitly_scoped_private = address.is_private and any(
        address.version == network.version and address in network
        for network in allowed_ip_networks
    )
    if not address.is_global and not explicitly_scoped_private:
        raise SyscallPolicyError("network_address_not_public")
    return address.compressed


@dataclass(frozen=True)
class NetworkArgumentsSchema(SyscallArgumentSchema):
    target_field: str
    allowed_fields: tuple[str, ...]
    allowed_schemes_and_ports: Mapping[str, tuple[int, ...]]
    resolver: Callable[[str, int], Iterable[str]] = _default_resolver
    allowed_ip_networks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.target_field not in self.allowed_fields:
            raise ValueError("target_field must be allowed")
        normalized: dict[str, tuple[int, ...]] = {}
        for scheme, ports in self.allowed_schemes_and_ports.items():
            canonical_scheme = str(scheme).strip().lower()
            if not canonical_scheme or not ports:
                raise ValueError("network scheme must have allowed ports")
            canonical_ports = tuple(dict.fromkeys(int(port) for port in ports))
            if any(port < 1 or port > 65535 for port in canonical_ports):
                raise ValueError("network ports must be in 1..65535")
            normalized[canonical_scheme] = canonical_ports
        object.__setattr__(
            self, "allowed_schemes_and_ports", MappingProxyType(normalized)
        )
        networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for raw_network in self.allowed_ip_networks:
            try:
                network = ipaddress.ip_network(raw_network, strict=True)
            except (TypeError, ValueError) as exc:
                raise ValueError("allowed_ip_networks must contain canonical CIDRs") from exc
            if network not in networks:
                networks.append(network)
        object.__setattr__(self, "allowed_ip_networks", tuple(networks))

    def normalize(self, arguments: Mapping[str, Any]) -> NormalizedSyscallArguments:
        if not isinstance(arguments, Mapping):
            raise SyscallPolicyError("arguments_must_be_object")
        present_targets = _TARGET_ALIASES.intersection(arguments)
        if len(present_targets) > 1:
            raise SyscallPolicyError("ambiguous_target_fields")
        if present_targets != {self.target_field}:
            raise SyscallPolicyError("network_target_required")
        unknown = set(arguments).difference(self.allowed_fields)
        if unknown:
            raise SyscallPolicyError("unexpected_argument_fields")
        raw_url = arguments.get(self.target_field)
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise SyscallPolicyError("network_target_required")
        try:
            parsed = urlsplit(raw_url)
            port = parsed.port
        except ValueError as exc:
            raise SyscallPolicyError("network_target_invalid") from exc
        scheme = parsed.scheme.lower()
        if scheme not in self.allowed_schemes_and_ports:
            raise SyscallPolicyError("network_scheme_forbidden")
        if parsed.username is not None or parsed.password is not None:
            raise SyscallPolicyError("network_userinfo_forbidden")
        if parsed.fragment:
            raise SyscallPolicyError("network_fragment_forbidden")
        hostname = parsed.hostname
        if hostname is None:
            raise SyscallPolicyError("network_hostname_required")
        try:
            hostname = hostname.encode("idna").decode("ascii").rstrip(".").lower()
        except UnicodeError as exc:
            raise SyscallPolicyError("network_hostname_invalid") from exc
        if not hostname:
            raise SyscallPolicyError("network_hostname_invalid")
        default_ports = {"http": 80, "https": 443, "ftp": 21}
        effective_port = port or default_ports.get(scheme)
        if effective_port is None or effective_port not in self.allowed_schemes_and_ports[scheme]:
            raise SyscallPolicyError("network_port_forbidden")

        try:
            literal = ipaddress.ip_address(hostname)
        except ValueError:
            resolved = tuple(
                dict.fromkeys(
                    _validated_ip(
                        item,
                        allowed_ip_networks=self.allowed_ip_networks,
                    )
                    for item in self.resolver(hostname, effective_port)
                )
            )
            if not resolved:
                raise SyscallPolicyError("network_resolution_empty")
        else:
            resolved = (
                _validated_ip(
                    literal.compressed,
                    allowed_ip_networks=self.allowed_ip_networks,
                ),
            )
            hostname = literal.compressed

        network_target = NetworkTarget(
            scheme=scheme,
            host=hostname,
            port=effective_port,
            path=parsed.path or "/",
            query=parsed.query,
            approved_ips=resolved,
        )
        canonical_target = network_target.canonical_url
        values = {
            key: value
            for key, value in arguments.items()
            if key != self.target_field
        }
        return NormalizedSyscallArguments(
            values=values,
            target_kind=TargetKind.NETWORK,
            canonical_target=canonical_target,
            network_target=network_target,
            privacy_scope=str(arguments.get("privacy_scope", "public")),
            public_side_effect=arguments.get("public_side_effect") is True,
        )


@dataclass(frozen=True)
class PathArgumentsSchema(SyscallArgumentSchema):
    target_field: str
    allowed_fields: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.target_field not in self.allowed_fields:
            raise ValueError("target_field must be allowed")

    def normalize(self, arguments: Mapping[str, Any]) -> NormalizedSyscallArguments:
        if not isinstance(arguments, Mapping):
            raise SyscallPolicyError("arguments_must_be_object")
        present_targets = _TARGET_ALIASES.intersection(arguments)
        if len(present_targets) > 1:
            raise SyscallPolicyError("ambiguous_target_fields")
        if present_targets != {self.target_field}:
            raise SyscallPolicyError("path_target_required")
        if set(arguments).difference(self.allowed_fields):
            raise SyscallPolicyError("unexpected_argument_fields")
        raw_path = arguments.get(self.target_field)
        if not isinstance(raw_path, str) or not raw_path.strip() or "\x00" in raw_path:
            raise SyscallPolicyError("path_target_invalid")
        try:
            canonical_target = str(Path(raw_path).expanduser().resolve(strict=False))
        except (OSError, RuntimeError) as exc:
            raise SyscallPolicyError("path_target_invalid") from exc
        values = {
            key: value
            for key, value in arguments.items()
            if key != self.target_field
        }
        values["target"] = canonical_target
        return NormalizedSyscallArguments(
            values=values,
            target_kind=TargetKind.PATH,
            canonical_target=canonical_target,
        )


_SERVICE_IDENTIFIER = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.@:-]{0,127}\Z")


@dataclass(frozen=True)
class ServiceArgumentsSchema(SyscallArgumentSchema):
    target_field: str
    allowed_fields: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.target_field not in self.allowed_fields:
            raise ValueError("target_field must be allowed")

    def normalize(self, arguments: Mapping[str, Any]) -> NormalizedSyscallArguments:
        if not isinstance(arguments, Mapping):
            raise SyscallPolicyError("arguments_must_be_object")
        present_targets = _TARGET_ALIASES.intersection(arguments)
        if len(present_targets) > 1:
            raise SyscallPolicyError("ambiguous_target_fields")
        if present_targets != {self.target_field}:
            raise SyscallPolicyError("service_target_required")
        if set(arguments).difference(self.allowed_fields):
            raise SyscallPolicyError("unexpected_argument_fields")
        raw_service = arguments.get(self.target_field)
        if not isinstance(raw_service, str) or _SERVICE_IDENTIFIER.fullmatch(raw_service) is None:
            raise SyscallPolicyError("service_target_invalid")
        values = {
            key: value
            for key, value in arguments.items()
            if key != self.target_field
        }
        values["target"] = raw_service
        return NormalizedSyscallArguments(
            values=values,
            target_kind=TargetKind.SERVICE,
            canonical_target=raw_service,
        )


@dataclass(frozen=True)
class UntargetedArgumentsSchema(SyscallArgumentSchema):
    allowed_fields: tuple[str, ...]

    def normalize(self, arguments: Mapping[str, Any]) -> NormalizedSyscallArguments:
        if not isinstance(arguments, Mapping):
            raise SyscallPolicyError("arguments_must_be_object")
        if _TARGET_ALIASES.intersection(arguments):
            raise SyscallPolicyError("target_field_forbidden")
        if set(arguments).difference(self.allowed_fields):
            raise SyscallPolicyError("unexpected_argument_fields")
        return NormalizedSyscallArguments(
            values=dict(arguments),
            target_kind=TargetKind.NONE,
            canonical_target=None,
        )


def _sensitive_key(value: str) -> bool:
    normalized = value.strip().lower().replace("-", "_")
    return any(
        normalized == part
        or normalized.startswith(f"{part}_")
        or normalized.endswith(f"_{part}")
        or f"_{part}_" in normalized
        for part in _SENSITIVE_KEY_PARTS
    )


def _sensitive_query_key(value: str) -> bool:
    normalized = value.strip().lower().replace("-", "_")
    return any(
        normalized == part
        or normalized.startswith(f"{part}_")
        or normalized.endswith(f"_{part}")
        or f"_{part}_" in normalized
        for part in _SENSITIVE_QUERY_KEY_PARTS
    )


def _redact_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return "[REDACTED_URL]"
    host = parsed.hostname
    if host is None:
        return "[REDACTED_URL]"
    display_host = f"[{host}]" if ":" in host else host
    netloc = display_host if port is None else f"{display_host}:{port}"
    if parsed.username is not None or parsed.password is not None:
        netloc = f"[REDACTED]@{netloc}"
    query = urlencode(
        [
            (key, "[REDACTED]" if _sensitive_query_key(key) else item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        ],
        doseq=True,
        safe="[]",
    )
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, parsed.fragment))


def _redact_sensitive_string(value: str) -> str:
    sanitized = _URL_PATTERN.sub(lambda match: _redact_url(match.group(0)), value)
    sanitized = _AUTHORIZATION_PATTERN.sub(r"\1[REDACTED]", sanitized)
    sanitized = _BEARER_PATTERN.sub("Bearer [REDACTED]", sanitized)
    sanitized = _KNOWN_TOKEN_PATTERN.sub("[REDACTED]", sanitized)
    return _SECRET_ASSIGNMENT_PATTERN.sub(r"\1\2[REDACTED]", sanitized)


def _redact_sensitive_content(value: Any) -> Any:
    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if _sensitive_key(str(key)):
                redacted[str(key)] = "[REDACTED]"
            else:
                redacted[str(key)] = _redact_sensitive_content(item)
        return redacted
    if isinstance(value, (tuple, list, set, frozenset)):
        return tuple(_redact_sensitive_content(item) for item in value)
    if isinstance(value, str):
        return _redact_sensitive_string(value)
    return value


_OUTPUT_METADATA_FIELDS = frozenset(
    {
        "artifact_ids",
        "attributes",
        "author_name",
        "connected",
        "count",
        "details",
        "evidence_ids",
        "items",
        "late",
        "message",
        "metrics",
        "ok",
        "proposal_ids",
        "reason",
        "references",
        "result_refs",
        "source",
        "source_ids",
        "status",
        "summary",
        "task_ids",
        "url",
        "warnings",
    }
)
_UNSAFE_OUTPUT_FIELD_PARTS = frozenset(
    {
        "blob",
        "body",
        "content",
        "document",
        "dump",
        "full",
        "html",
        "log",
        "payload",
        "prompt",
        "raw",
        "response",
        "stderr",
        "stdout",
        "text",
        "trace",
        "transcript",
    }
)
_OUTPUT_ID_LIST_FIELDS = frozenset(
    {
        "artifact_ids",
        "evidence_ids",
        "proposal_ids",
        "result_refs",
        "source_ids",
        "task_ids",
    }
)
_OUTPUT_BOOLEAN_FIELDS = frozenset({"connected", "late", "ok"})
_OUTPUT_TEXT_FIELDS = frozenset(
    {
        "author_name",
        "message",
        "reason",
        "source",
        "status",
        "summary",
        "url",
    }
)
_OUTPUT_REFERENCE_RECORD_FIELDS = frozenset({"attributes", "details"})
_OUTPUT_REFERENCE_LIST_FIELDS = frozenset({"items", "references"})
_REFERENCE_ID_FIELDS = frozenset(
    {
        "artifact_id",
        "context_receipt_sha256",
        "dossier_id",
        "evidence_id",
        "id",
        "lease_id",
        "process_id",
        "proposal_id",
        "receipt_id",
        "request_id",
        "result_ref",
        "sha256",
        "source_id",
        "task_id",
    }
)
_REFERENCE_BOOLEAN_FIELDS = frozenset({"ok"})
_REFERENCE_NUMBER_FIELDS = frozenset({"count", "index", "score"})
_METADATA_KEY = re.compile(r"\A[a-zA-Z][a-zA-Z0-9_.-]{0,127}\Z")
_REFERENCE_TOKEN = re.compile(r"\A[a-zA-Z0-9][a-zA-Z0-9._:/@+-]{0,511}\Z")
_REFERENCE_LABEL_TOKEN = re.compile(r"\A[a-zA-Z][a-zA-Z0-9_.:-]{0,63}\Z")
_MAX_METADATA_DEPTH = 3
_MAX_METADATA_ITEMS = 512
_MAX_METADATA_STRING_LENGTH = 1024
_MAX_METADATA_STRING_CHARS = 16384


def _output_key_parts(key: str) -> frozenset[str]:
    return frozenset(part for part in re.split(r"[^a-z0-9]+", key.lower()) if part)


def _consume_metadata_budget(
    budget: dict[str, int],
    *,
    string_chars: int = 0,
) -> None:
    budget["items"] += 1
    budget["string_chars"] += string_chars
    if budget["items"] > _MAX_METADATA_ITEMS:
        raise ValueError("output_metadata_too_large")
    if budget["string_chars"] > _MAX_METADATA_STRING_CHARS:
        raise ValueError("output_metadata_too_large")


def _validate_metadata_key(key: str) -> None:
    if _METADATA_KEY.fullmatch(key) is None:
        raise ValueError("invalid_output_field")
    if _output_key_parts(key) & _UNSAFE_OUTPUT_FIELD_PARTS:
        raise ValueError(f"unsafe_output_field:{key}")


def _validate_metadata_string(value: Any, budget: dict[str, int]) -> str:
    if not isinstance(value, str):
        raise ValueError("output_metadata_value_not_allowed")
    if len(value) > _MAX_METADATA_STRING_LENGTH:
        raise ValueError("output_metadata_string_too_large")
    _consume_metadata_budget(budget, string_chars=len(value))
    return _redact_sensitive_string(value)


def _validate_reference_token(value: Any, budget: dict[str, int]) -> str:
    validated = _validate_metadata_string(value, budget)
    if _REFERENCE_TOKEN.fullmatch(validated) is None:
        raise ValueError("output_field_requires_reference")
    return validated


def _validate_reference_label_token(value: Any, budget: dict[str, int]) -> str:
    validated = _validate_metadata_string(value, budget)
    if _REFERENCE_LABEL_TOKEN.fullmatch(validated) is None:
        raise ValueError("output_field_requires_reference_label")
    return validated


def _validate_reference_name(value: Any, budget: dict[str, int]) -> str:
    validated = _validate_metadata_string(value, budget)
    if len(validated) > 128 or not validated.strip() or "\n" in validated or "\r" in validated:
        raise ValueError("output_field_requires_short_name")
    if any(
        ord(character) < 32
        or unicodedata.category(character).startswith("C")
        or unicodedata.category(character) in {"Zl", "Zp"}
        for character in validated
    ):
        raise ValueError("output_field_requires_short_name")
    return validated


def _validate_http_hostname(hostname: str) -> None:
    try:
        ipaddress.ip_address(hostname)
        return
    except ValueError:
        pass
    try:
        ascii_hostname = hostname.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise ValueError("output_field_requires_safe_url") from error
    if len(ascii_hostname) > 253:
        raise ValueError("output_field_requires_safe_url")
    labels = ascii_hostname.rstrip(".").split(".")
    if not labels or any(
        not label
        or len(label) > 63
        or re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
        is None
        for label in labels
    ):
        raise ValueError("output_field_requires_safe_url")


def _validate_reference_url(value: Any, budget: dict[str, int]) -> str:
    if not isinstance(value, str):
        raise ValueError("output_metadata_value_not_allowed")
    if len(value) > _MAX_METADATA_STRING_LENGTH:
        raise ValueError("output_metadata_string_too_large")
    _consume_metadata_budget(budget, string_chars=len(value))
    validated = value
    if any(
        character.isspace() or unicodedata.category(character).startswith("C")
        for character in validated
    ):
        raise ValueError("output_field_requires_safe_url")
    try:
        parsed = urlsplit(validated)
        authority = parsed.netloc.rsplit("@", 1)[-1]
        hostname = parsed.hostname
        username = parsed.username
        password = parsed.password
        port = parsed.port
    except ValueError as error:
        raise ValueError("output_field_requires_safe_url") from error
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or username is not None
        or password is not None
        or authority.endswith(":")
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("output_field_requires_safe_url")
    for key, item in parse_qsl(parsed.query, keep_blank_values=True):
        if _sensitive_key(key) or _output_key_parts(key) & _SENSITIVE_QUERY_KEY_PARTS:
            raise ValueError("output_field_requires_safe_url")
        if (
            _KNOWN_TOKEN_PATTERN.search(item)
            or _BEARER_PATTERN.search(item)
            or _SECRET_ASSIGNMENT_PATTERN.search(item)
        ):
            raise ValueError("output_field_requires_safe_url")
    if authority.startswith("["):
        closing_bracket = authority.find("]")
        if closing_bracket < 0:
            raise ValueError("output_field_requires_safe_url")
        suffix = authority[closing_bracket + 1 :]
        if suffix and re.fullmatch(r":[0-9]{1,5}", suffix) is None:
            raise ValueError("output_field_requires_safe_url")
        try:
            ipaddress.IPv6Address(authority[1:closing_bracket])
        except ValueError as error:
            raise ValueError("output_field_requires_safe_url") from error
    else:
        _validate_http_hostname(hostname)
    return validated


def _validate_reference_record(
    value: Any,
    *,
    depth: int,
    budget: dict[str, int],
) -> dict[str, Any]:
    if depth > _MAX_METADATA_DEPTH:
        raise ValueError("output_metadata_too_deep")
    if not isinstance(value, Mapping):
        raise ValueError("output_metadata_value_not_allowed")
    _consume_metadata_budget(budget)
    validated: dict[str, Any] = {}
    for raw_key, item in value.items():
        key = str(raw_key)
        _validate_metadata_key(key)
        _consume_metadata_budget(budget, string_chars=len(key))
        if _sensitive_key(key):
            validated[key] = "[REDACTED]"
        elif key in _REFERENCE_ID_FIELDS:
            validated[key] = _validate_reference_token(item, budget)
        elif key in {"status", "type"}:
            validated[key] = _validate_reference_label_token(item, budget)
        elif key == "name":
            validated[key] = _validate_reference_name(item, budget)
        elif key == "url":
            validated[key] = _validate_reference_url(item, budget)
        elif key in _REFERENCE_BOOLEAN_FIELDS and isinstance(item, bool):
            _consume_metadata_budget(budget)
            validated[key] = item
        elif (
            key in _REFERENCE_NUMBER_FIELDS
            and not isinstance(item, bool)
            and isinstance(item, (int, float))
            and isfinite(float(item))
        ):
            _consume_metadata_budget(budget)
            validated[key] = item
        else:
            raise ValueError(f"nested_output_field_not_allowlisted:{key}")
    return validated


def _validate_reference_list(
    value: Any,
    *,
    depth: int,
    budget: dict[str, int],
) -> tuple[Any, ...]:
    if depth > _MAX_METADATA_DEPTH:
        raise ValueError("output_metadata_too_deep")
    if not isinstance(value, (tuple, list, set, frozenset)):
        raise ValueError("output_metadata_value_not_allowed")
    _consume_metadata_budget(budget)
    validated: list[Any] = []
    for item in value:
        if isinstance(item, str):
            validated.append(_validate_reference_token(item, budget))
        else:
            validated.append(
                _validate_reference_record(
                    item,
                    depth=depth + 1,
                    budget=budget,
                )
            )
    return tuple(validated)


def _validate_text_list(value: Any, budget: dict[str, int]) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list, set, frozenset)):
        raise ValueError("output_metadata_value_not_allowed")
    _consume_metadata_budget(budget)
    return tuple(_validate_metadata_string(item, budget) for item in value)


def _validate_metrics(value: Any, budget: dict[str, int]) -> dict[str, int | float]:
    if not isinstance(value, Mapping):
        raise ValueError("output_metadata_value_not_allowed")
    _consume_metadata_budget(budget)
    validated: dict[str, int | float] = {}
    for raw_key, item in value.items():
        key = str(raw_key)
        _validate_metadata_key(key)
        _consume_metadata_budget(budget, string_chars=len(key))
        if (
            isinstance(item, bool)
            or not isinstance(item, (int, float))
            or not isfinite(float(item))
        ):
            raise ValueError("output_metadata_value_not_allowed")
        _consume_metadata_budget(budget)
        validated[key] = item
    return validated


def _validate_output_metadata(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("output must be a JSON object")
    budget = {"items": 0, "string_chars": 0}
    _consume_metadata_budget(budget)
    validated: dict[str, Any] = {}
    for raw_key, item in value.items():
        key = str(raw_key)
        _validate_metadata_key(key)
        _consume_metadata_budget(budget, string_chars=len(key))
        if _sensitive_key(key):
            validated[key] = "[REDACTED]"
        elif key not in _OUTPUT_METADATA_FIELDS:
            raise ValueError(f"output_field_not_allowlisted:{key}")
        elif key in _OUTPUT_ID_LIST_FIELDS:
            validated[key] = _validate_reference_list(
                item,
                depth=1,
                budget=budget,
            )
            if any(not isinstance(entry, str) for entry in validated[key]):
                raise ValueError("output_metadata_value_not_allowed")
        elif key in _OUTPUT_BOOLEAN_FIELDS and isinstance(item, bool):
            _consume_metadata_budget(budget)
            validated[key] = item
        elif key == "count" and not isinstance(item, bool) and isinstance(item, int):
            if item < 0:
                raise ValueError("output_metadata_value_not_allowed")
            _consume_metadata_budget(budget)
            validated[key] = item
        elif key in _OUTPUT_TEXT_FIELDS:
            validated[key] = _validate_metadata_string(item, budget)
        elif key in _OUTPUT_REFERENCE_RECORD_FIELDS:
            validated[key] = _validate_reference_record(
                item,
                depth=1,
                budget=budget,
            )
        elif key in _OUTPUT_REFERENCE_LIST_FIELDS:
            validated[key] = _validate_reference_list(
                item,
                depth=1,
                budget=budget,
            )
        elif key == "metrics":
            validated[key] = _validate_metrics(item, budget)
        elif key == "warnings":
            validated[key] = _validate_text_list(item, budget)
        else:
            raise ValueError("output_metadata_value_not_allowed")
    return validated


def _canonical_output_metadata(value: Any) -> Mapping[str, Any]:
    validated = _validate_output_metadata(value)
    frozen = freeze_json(validated)
    if not isinstance(frozen, Mapping):
        raise TypeError("output must be a JSON object")
    return frozen


def _finite_nonnegative(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite nonnegative number")
    numeric = float(value)
    if not isfinite(numeric) or numeric < 0.0:
        raise ValueError(f"{name} must be a finite nonnegative number")
    return numeric


@dataclass(frozen=True)
class ResourceUsage:
    model_cost_usd: float = 0.0
    compute_cost_usd: float = 0.0
    wall_seconds: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "model_cost_usd",
            _finite_nonnegative("model_cost_usd", self.model_cost_usd),
        )
        object.__setattr__(
            self,
            "compute_cost_usd",
            _finite_nonnegative("compute_cost_usd", self.compute_cost_usd),
        )
        if (
            isinstance(self.wall_seconds, bool)
            or not isinstance(self.wall_seconds, int)
            or self.wall_seconds < 0
        ):
            raise ValueError("wall_seconds must be a nonnegative integer")

    def to_payload(self) -> dict[str, float | int]:
        return {
            "model_cost_usd": self.model_cost_usd,
            "compute_cost_usd": self.compute_cost_usd,
            "wall_seconds": self.wall_seconds,
        }


def syscall_usage_payload(value: Any) -> dict[str, float | int]:
    if isinstance(value, ResourceUsage):
        return value.to_payload()
    if not isinstance(value, Mapping) or set(value) != {
        "model_cost_usd",
        "compute_cost_usd",
        "wall_seconds",
    }:
        raise ValueError("resource usage must contain the exact usage keys")
    usage = ResourceUsage(
        model_cost_usd=value["model_cost_usd"],
        compute_cost_usd=value["compute_cost_usd"],
        wall_seconds=value["wall_seconds"],
    )
    return usage.to_payload()


@dataclass(frozen=True)
class SyscallRequest:
    request_id: str
    process_id: str
    lease_id: str
    dossier_id: str
    context_receipt_sha256: str
    capability: Capability | str
    operation: str
    arguments: Mapping[str, Any]
    estimated_usage: ResourceUsage = ResourceUsage()

    def __post_init__(self) -> None:
        for name in (
            "request_id",
            "process_id",
            "lease_id",
            "dossier_id",
            "context_receipt_sha256",
            "operation",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a nonempty string")
        if not isinstance(self.capability, (Capability, str)):
            raise ValueError("unknown_capability")
        if isinstance(self.capability, str) and not self.capability.strip():
            raise ValueError("unknown_capability")
        if not isinstance(self.estimated_usage, ResourceUsage):
            raise TypeError("estimated_usage must be ResourceUsage")
        frozen_arguments = freeze_json(_redact_sensitive_content(self.arguments))
        if not isinstance(frozen_arguments, Mapping):
            raise TypeError("arguments must be a JSON object")
        object.__setattr__(self, "arguments", frozen_arguments)

    @property
    def sha256(self) -> str:
        payload = {
            "arguments": to_plain_json(self.arguments),
            "capability": (
                self.capability.value
                if isinstance(self.capability, Capability)
                else self.capability
            ),
            "context_receipt_sha256": self.context_receipt_sha256,
            "dossier_id": self.dossier_id,
            "estimated_usage": self.estimated_usage.to_payload(),
            "lease_id": self.lease_id,
            "operation": self.operation,
            "process_id": self.process_id,
            "request_id": self.request_id,
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class SyscallResult:
    output: Mapping[str, Any]
    # Driver-reported costs are diagnostic only in Stage A. The broker reconciles
    # measured wall time and ignores model/compute values until Stage C provides a
    # kernel-verified provider gateway receipt.
    usage: ResourceUsage = ResourceUsage()

    def __post_init__(self) -> None:
        if not isinstance(self.usage, ResourceUsage):
            raise TypeError("usage must be ResourceUsage")
        object.__setattr__(self, "output", _canonical_output_metadata(self.output))


@dataclass(frozen=True)
class SyscallReceipt:
    request_id: str
    request_sha256: str
    process_id: str
    lease_id: str
    dossier_id: str
    context_receipt_sha256: str
    capability: Capability
    operation: str
    status: str
    output: Mapping[str, Any]
    usage: ResourceUsage
    error_type: str | None
    started_at: str
    finished_at: str

    def __post_init__(self) -> None:
        for name in (
            "request_id",
            "request_sha256",
            "process_id",
            "lease_id",
            "dossier_id",
            "context_receipt_sha256",
            "operation",
            "started_at",
            "finished_at",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a nonempty string")
        if self.status not in {"completed", "failed"}:
            raise ValueError("receipt status must be completed or failed")
        if self.status == "completed" and self.error_type is not None:
            raise ValueError("completed receipt must not contain error_type")
        if self.status == "failed" and (
            not isinstance(self.error_type, str) or not self.error_type.isidentifier()
        ):
            raise ValueError("failed receipt requires a safe error_type")
        try:
            started = datetime.fromisoformat(self.started_at.replace("Z", "+00:00"))
            finished = datetime.fromisoformat(self.finished_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("receipt timestamps must be ISO-8601") from exc
        if finished < started:
            raise ValueError("receipt finished_at precedes started_at")
        if not isinstance(self.capability, Capability):
            object.__setattr__(self, "capability", Capability(self.capability))
        if not isinstance(self.usage, ResourceUsage):
            raise TypeError("receipt usage must be ResourceUsage")
        object.__setattr__(self, "output", _canonical_output_metadata(self.output))

    def to_payload(self) -> dict[str, Any]:
        return {
            "capability": self.capability.value,
            "context_receipt_sha256": self.context_receipt_sha256,
            "dossier_id": self.dossier_id,
            "error_type": self.error_type,
            "finished_at": self.finished_at,
            "lease_id": self.lease_id,
            "operation": self.operation,
            "output": to_plain_json(self.output),
            "process_id": self.process_id,
            "request_id": self.request_id,
            "request_sha256": self.request_sha256,
            "started_at": self.started_at,
            "status": self.status,
            "usage": self.usage.to_payload(),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> SyscallReceipt:
        return cls(
            request_id=str(payload["request_id"]),
            request_sha256=str(payload["request_sha256"]),
            process_id=str(payload["process_id"]),
            lease_id=str(payload["lease_id"]),
            dossier_id=str(payload["dossier_id"]),
            context_receipt_sha256=str(payload["context_receipt_sha256"]),
            capability=Capability(str(payload["capability"])),
            operation=str(payload["operation"]),
            status=str(payload["status"]),
            output=payload["output"],
            usage=ResourceUsage(**syscall_usage_payload(payload["usage"])),
            error_type=(
                str(payload["error_type"])
                if payload.get("error_type") is not None
                else None
            ),
            started_at=str(payload["started_at"]),
            finished_at=str(payload["finished_at"]),
        )


@dataclass(frozen=True)
class SyscallHandler:
    operation: str
    required_capability: Capability
    argument_schema: SyscallArgumentSchema
    invoke: Callable[[Mapping[str, Any], DriverExecutionContext], SyscallResult]

    def __post_init__(self) -> None:
        if not isinstance(self.operation, str) or not self.operation.strip():
            raise ValueError("handler operation must be a nonempty string")
        if not isinstance(self.required_capability, Capability):
            raise TypeError("handler required_capability must be Capability")
        if not isinstance(self.argument_schema, SyscallArgumentSchema):
            raise TypeError("handler argument_schema must be SyscallArgumentSchema")
        if not callable(self.invoke):
            raise TypeError("handler_invoke_must_be_callable")


_STAGE_A_IN_PROCESS_OPERATIONS = frozenset(
    {(Capability.CONTEXT_REQUEST, "context.inspect")}
)


class SyscallBroker:
    def __init__(
        self,
        repository: SQLMicrokernelRepository,
        *,
        lease_broker: LeaseBroker | None = None,
        now: Callable[[], str] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.repository = repository
        self.now = now
        self.lease_broker = lease_broker or LeaseBroker(repository, now=now)
        self.monotonic = monotonic
        self._handlers: dict[str, SyscallHandler] = {}
        self.__completion_authority = (
            repository._claim_syscall_broker_authority()
        )

    def register(self, handler: SyscallHandler) -> None:
        if not isinstance(handler, SyscallHandler):
            raise TypeError("handler must be SyscallHandler")
        if handler.operation in self._handlers:
            raise SyscallRegistrationError("operation_already_registered")
        self._handlers[handler.operation] = handler

    def _policy_context(
        self,
        request: SyscallRequest,
        normalized: NormalizedSyscallArguments,
    ) -> None:
        try:
            process = self.repository.get_process(request.process_id)
        except ProcessNotFound as exc:
            raise SyscallPolicyError("process_not_found") from exc
        if process.state.value != "running":
            raise SyscallPolicyError("process_not_running")
        if process.autonomy_lease_id is None:
            raise SyscallPolicyError("process_lease_missing")
        if process.autonomy_lease_id != request.lease_id:
            raise SyscallPolicyError("process_lease_mismatch")
        if process.dossier_id != request.dossier_id:
            raise SyscallPolicyError("process_dossier_mismatch")
        if process.checkpoint.get("context_receipt_sha256") != (
            request.context_receipt_sha256
        ):
            raise SyscallPolicyError("context_receipt_mismatch")
        try:
            lease = self.repository.get_lease(process.autonomy_lease_id)
        except LeaseNotFound as exc:
            raise SyscallPolicyError("lease_not_found") from exc
        try:
            process_usage = syscall_usage_payload(
                process.checkpoint.get("budget_usage")
            )
        except (TypeError, ValueError) as exc:
            raise SyscallPolicyError("malformed_process_budget_usage") from exc
        process_limits = {
            "model_cost_usd": process.budget.max_model_cost_usd,
            "compute_cost_usd": process.budget.max_compute_cost_usd,
            "wall_seconds": process.budget.max_wall_seconds,
        }
        process_error_names = {
            "model_cost_usd": "process_model_budget_exhausted",
            "compute_cost_usd": "process_compute_budget_exhausted",
            "wall_seconds": "process_wall_budget_exhausted",
        }
        estimated_usage = request.estimated_usage.to_payload()
        for name, requested in estimated_usage.items():
            if process_usage[name] + requested > process_limits[name]:
                raise SyscallPolicyError(process_error_names[name])
        path_target = (
            normalized.canonical_target
            if normalized.target_kind is TargetKind.PATH
            else None
        )
        service_target = (
            normalized.canonical_target
            if normalized.target_kind is TargetKind.SERVICE
            else None
        )
        network_target = (
            normalized.canonical_target
            if normalized.target_kind is TargetKind.NETWORK
            else None
        )
        decision = self.lease_broker.authorize(
            lease,
            capability=request.capability,
            dossier_id=request.dossier_id,
            target=path_target,
            service=service_target,
            network_target=network_target,
            privacy_scope=normalized.privacy_scope,
            public_side_effect=normalized.public_side_effect,
            model_cost_usd=request.estimated_usage.model_cost_usd,
            compute_cost_usd=request.estimated_usage.compute_cost_usd,
            wall_seconds=request.estimated_usage.wall_seconds,
        )
        if not decision.allowed:
            raise SyscallPolicyError(decision.reason)

    @staticmethod
    def _receipt(
        request: SyscallRequest,
        *,
        status: str,
        output: Mapping[str, Any],
        usage: ResourceUsage,
        error_type: str | None,
        started_at: str,
        finished_at: str,
    ) -> SyscallReceipt:
        return SyscallReceipt(
            request_id=request.request_id,
            request_sha256=request.sha256,
            process_id=request.process_id,
            lease_id=request.lease_id,
            dossier_id=request.dossier_id,
            context_receipt_sha256=request.context_receipt_sha256,
            capability=request.capability,
            operation=request.operation,
            status=status,
            output=output,
            usage=usage,
            error_type=error_type,
            started_at=started_at,
            finished_at=finished_at,
        )

    def _mark_outcome_unknown(
        self,
        request: SyscallRequest,
        *,
        reason_type: str,
        marked_at_fallback: str | None = None,
    ) -> None:
        try:
            marked_at = self.now()
        except BaseException:
            marked_at = marked_at_fallback or utc_now()
        self.repository.mark_syscall_outcome_unknown(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            reason_type=(
                reason_type if reason_type.isidentifier() else "DriverOutcomeUnknown"
            ),
            marked_at=marked_at,
        )

    def _attempt_mark_outcome_unknown(
        self,
        request: SyscallRequest,
        *,
        reason_type: str,
        marked_at_fallback: str | None = None,
    ) -> None:
        last_error: BaseException | None = None
        blocker = f"reconcile_syscall_outcome:{request.request_id}"
        for _attempt in range(2):
            try:
                self._mark_outcome_unknown(
                    request,
                    reason_type=reason_type,
                    marked_at_fallback=marked_at_fallback,
                )
            except BaseException as error:
                last_error = error
            try:
                durable = self.repository.inspect_syscall_request(
                    process_id=request.process_id,
                    request_id=request.request_id,
                    request_sha256=request.sha256,
                )
                process = self.repository.get_process(request.process_id)
            except BaseException as error:
                last_error = error
                continue
            if durable.get("status") == "replay":
                return
            if (
                durable.get("status") == "outcome_unknown"
                and process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
                and blocker in process.blockers
            ):
                return
        raise SyscallOutcomePersistenceError(
            "outcome_unknown_persistence_failed"
        ) from last_error

    def _invoke_handler(
        self,
        request: SyscallRequest,
        handler: SyscallHandler,
        normalized: NormalizedSyscallArguments,
        *,
        marked_at_fallback: str,
    ) -> SyscallResult:
        started_monotonic = self.monotonic()
        cancel_event = threading.Event()
        context = DriverExecutionContext(
            request_id=request.request_id,
            deadline_monotonic=(
                started_monotonic + request.estimated_usage.wall_seconds
            ),
            cancel_event=cancel_event,
            monotonic=self.monotonic,
        )
        try:
            result = handler.invoke(normalized.values, context)
        except BaseException as error:
            # Once dispatch begins, the handler's account of side effects is not
            # authoritative. Every exception requires explicit reconciliation.
            self._attempt_mark_outcome_unknown(
                request,
                reason_type=type(error).__name__,
                marked_at_fallback=marked_at_fallback,
            )
            raise SyscallAmbiguousOutcome("outcome_unknown") from error
        try:
            elapsed = max(0.0, self.monotonic() - started_monotonic)
            measured_wall_seconds = int(ceil(elapsed)) if elapsed > 0.0 else 0
            if not isinstance(result, SyscallResult):
                raise TypeError("InvalidDriverResult")
            trusted_usage = ResourceUsage(
                wall_seconds=measured_wall_seconds,
            )
            return SyscallResult(
                output=result.output,
                usage=trusted_usage,
            )
        except BaseException as error:
            reason_type = (
                "InvalidDriverResult"
                if isinstance(error, TypeError) and str(error) == "InvalidDriverResult"
                else type(error).__name__
            )
            self._attempt_mark_outcome_unknown(
                request,
                reason_type=reason_type,
                marked_at_fallback=marked_at_fallback,
            )
            raise SyscallAmbiguousOutcome("outcome_unknown") from error

    def _finish_authenticated(
        self,
        request: SyscallRequest,
        *,
        receipt: SyscallReceipt,
        actual_usage: ResourceUsage,
        completion_capability: Any,
        finished_at: str,
    ) -> SyscallReceipt:
        try:
            completion_proof = completion_capability.seal(
                receipt=receipt,
                actual_usage=actual_usage,
                finished_at=finished_at,
            )
            stored = self.repository.finish_syscall(
                process_id=request.process_id,
                request_id=request.request_id,
                request_sha256=request.sha256,
                receipt=receipt,
                actual_usage=actual_usage,
                completion_proof=completion_proof,
                finished_at=finished_at,
            )
            return SyscallReceipt.from_payload(stored)
        except BaseException as error:
            # A commit may have succeeded before the connection failed. Replay a
            # canonical durable receipt if present; otherwise retain the reservation.
            try:
                state = self.repository.inspect_syscall_request(
                    process_id=request.process_id,
                    request_id=request.request_id,
                    request_sha256=request.sha256,
                )
                if state.get("status") == "replay" and isinstance(
                    state.get("receipt"), Mapping
                ):
                    return SyscallReceipt.from_payload(state["receipt"])
            except BaseException:
                pass
            self._attempt_mark_outcome_unknown(
                request,
                reason_type=type(error).__name__,
                marked_at_fallback=finished_at,
            )
            raise SyscallAmbiguousOutcome("outcome_unknown") from error

    def execute(self, request: SyscallRequest) -> SyscallReceipt:
        if not isinstance(request, SyscallRequest):
            raise TypeError("request must be SyscallRequest")
        existing = self.repository.inspect_syscall_request(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
        )
        existing_status = str(existing.get("status"))
        if existing_status == "replay":
            stored = existing.get("receipt")
            if not isinstance(stored, Mapping):
                raise SyscallPolicyError("malformed_stored_receipt")
            return SyscallReceipt.from_payload(stored)
        if existing_status in {"recovery_required", "outcome_unknown"}:
            raise SyscallRecoveryRequired("ambiguous_started_request")
        if existing_status == "in_flight":
            raise SyscallInFlightError("one_in_flight_syscall")
        if existing_status == "request_id_conflict":
            raise SyscallIdempotencyConflict("request_id_conflict")
        if existing_status != "new":
            raise SyscallPolicyError(existing_status)
        if not isinstance(request.capability, Capability):
            raise SyscallPolicyError("unknown_capability")
        if request.estimated_usage.wall_seconds <= 0:
            raise SyscallPolicyError("wall_reservation_required")
        handler = self._handlers.get(request.operation)
        if handler is None:
            raise SyscallPolicyError("unknown_operation")
        if handler.required_capability is not request.capability:
            raise SyscallPolicyError("operation_capability_mismatch")
        if (request.capability, request.operation) not in _STAGE_A_IN_PROCESS_OPERATIONS:
            raise SyscallPolicyError("isolated_executor_required")
        normalized = handler.argument_schema.normalize(request.arguments)
        if (
            normalized.target_kind is not TargetKind.NONE
            or normalized.public_side_effect
        ):
            raise SyscallPolicyError("isolated_executor_required")
        self._policy_context(request, normalized)
        started_at = self.now()
        reservation = self.repository.reserve_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            expected_lease_id=request.lease_id,
            expected_dossier_id=request.dossier_id,
            context_receipt_sha256=request.context_receipt_sha256,
            capability=request.capability.value,
            operation=request.operation,
            estimated_usage=request.estimated_usage.to_payload(),
            broker_authority=self.__completion_authority,
            reserved_at=started_at,
        )
        status = str(reservation.get("status"))
        if status == "replay":
            stored = reservation.get("receipt")
            if not isinstance(stored, Mapping):
                raise SyscallPolicyError("malformed_stored_receipt")
            return SyscallReceipt.from_payload(stored)
        if status in {"recovery_required", "outcome_unknown"}:
            raise SyscallRecoveryRequired("ambiguous_started_request")
        if status == "in_flight":
            raise SyscallInFlightError("one_in_flight_syscall")
        if status == "request_id_conflict":
            raise SyscallIdempotencyConflict("request_id_conflict")
        if status != "reserved":
            raise SyscallPolicyError(status)
        completion_capability = reservation.get("completion_capability")
        if completion_capability is None or not callable(
            getattr(completion_capability, "seal", None)
        ):
            self._attempt_mark_outcome_unknown(
                request,
                reason_type="CompletionAuthorityMissing",
                marked_at_fallback=started_at,
            )
            raise SyscallAmbiguousOutcome("outcome_unknown")

        try:
            result = self._invoke_handler(
                request,
                handler,
                normalized,
                marked_at_fallback=started_at,
            )
            finished_at = self.now()
            actual = result.usage.to_payload()
            estimated = request.estimated_usage.to_payload()
            if any(actual[name] > estimated[name] for name in actual):
                receipt = self._receipt(
                    request,
                    status="failed",
                    output={},
                    usage=result.usage,
                    error_type="UsageExceededReservation",
                    started_at=started_at,
                    finished_at=finished_at,
                )
                return self._finish_authenticated(
                    request,
                    receipt=receipt,
                    actual_usage=result.usage,
                    completion_capability=completion_capability,
                    finished_at=finished_at,
                )

            receipt = self._receipt(
                request,
                status="completed",
                output=result.output,
                usage=result.usage,
                error_type=None,
                started_at=started_at,
                finished_at=finished_at,
            )
            return self._finish_authenticated(
                request,
                receipt=receipt,
                actual_usage=result.usage,
                completion_capability=completion_capability,
                finished_at=finished_at,
            )
        except (SyscallAmbiguousOutcome, SyscallOutcomePersistenceError):
            raise
        except BaseException as error:
            self._attempt_mark_outcome_unknown(
                request,
                reason_type=type(error).__name__,
                marked_at_fallback=started_at,
            )
            raise SyscallAmbiguousOutcome("outcome_unknown") from error


__all__ = [
    "ResourceUsage",
    "DriverExecutionContext",
    "NetworkArgumentsSchema",
    "NetworkTarget",
    "NormalizedSyscallArguments",
    "PathArgumentsSchema",
    "ServiceArgumentsSchema",
    "SyscallAmbiguousOutcome",
    "SyscallArgumentSchema",
    "SyscallBroker",
    "SyscallDeterministicFailure",
    "SyscallError",
    "SyscallHandler",
    "SyscallIdempotencyConflict",
    "SyscallInFlightError",
    "SyscallOutcomePersistenceError",
    "SyscallPolicyError",
    "SyscallReceipt",
    "SyscallRecoveryRequired",
    "SyscallRegistrationError",
    "SyscallRequest",
    "SyscallResult",
    "TargetKind",
    "UntargetedArgumentsSchema",
    "syscall_usage_payload",
]
