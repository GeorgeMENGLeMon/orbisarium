from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal, Self
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

_ALLOWED_ENDPOINTS = frozenset({"/v1/responses", "/v1/chat/completions"})
_SAFE_HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,100}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_MAX_REQUEST_BYTES = 16 * 1024 * 1024
_MAX_RESPONSE_BYTES = 64 * 1024 * 1024


class GatewayVerificationError(ValueError):
    """The provider event stream does not match the frozen expected calls."""


@dataclass(frozen=True, slots=True)
class GatewayCallEvent:
    gateway_call_id: str
    experiment_request_id: str
    experiment_request_sha256: str
    authority_id: str
    endpoint: str
    model: str
    client_request_id: str | None
    request_body_sha256: str
    prompt_sha256: str
    provider_request_id: str | None
    upstream_response_id: str | None
    structured_output_sha256: str | None
    usage_json: str
    http_status: int
    started_at: str
    completed_at: str
    response_body_sha256: str

    def to_public_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["usage"] = json.loads(self.usage_json)
        del payload["usage_json"]
        return payload


@dataclass(frozen=True, slots=True)
class ExpectedProviderCall:
    prompt_sha256: str
    provider_request_id: str
    structured_output_sha256: str

    def __post_init__(self) -> None:
        _require_sha256(self.prompt_sha256, "prompt_sha256")
        _require_sha256(self.structured_output_sha256, "structured_output_sha256")
        if not str(self.provider_request_id).strip():
            raise ValueError("provider_request_id is required")


@dataclass(frozen=True, slots=True)
class ProviderGatewayAttestation:
    attestation_sha256: str
    experiment_request_id: str
    experiment_request_sha256: str
    authority_id: str
    expected_model: str
    call_count: int
    successful_call_count: int
    retry_count: int
    comparison_mode: Literal["sequence", "set"]


@dataclass(frozen=True, slots=True)
class ProviderGatewayEventArtifact:
    artifact_sha256: str
    experiment_request_id: str
    experiment_request_sha256: str
    authority_id: str
    expected_model: str
    gateway_owner_uid: int
    max_call_count: int
    events: tuple[GatewayCallEvent, ...]


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_json_sha256(value: object) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _require_text(value: object, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _require_sha256(value: object, name: str) -> str:
    normalized = _require_text(value, name).lower()
    if _SHA256.fullmatch(normalized) is None:
        raise ValueError(f"{name} must be a SHA-256 digest")
    return normalized


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _content_text(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        return []
    text: list[str] = []
    for item in value:
        if isinstance(item, str):
            text.append(item)
            continue
        if not isinstance(item, Mapping):
            continue
        item_type = str(item.get("type") or "")
        if item_type in {"text", "input_text"} and isinstance(item.get("text"), str):
            text.append(str(item["text"]))
    return text


def _extract_user_prompt(payload: Mapping[str, object], endpoint: str) -> str:
    if endpoint == "/v1/responses":
        input_value = payload.get("input")
        if isinstance(input_value, str):
            return input_value
        messages = input_value
    else:
        messages = payload.get("messages")
    if not isinstance(messages, list):
        raise TypeError("request is missing a user prompt")
    parts: list[str] = []
    for message in messages:
        if not isinstance(message, Mapping) or message.get("role") != "user":
            continue
        parts.extend(_content_text(message.get("content")))
    if not parts:
        raise ValueError("request is missing a user prompt")
    return "\n".join(parts)


def _safe_usage(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, list):
        return [_safe_usage(item) for item in value if not isinstance(item, str)]
    if isinstance(value, Mapping):
        result: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,80}", key):
                continue
            if isinstance(item, str):
                continue
            result[key] = _safe_usage(item)
        return result
    return None


def _provider_output_text(payload: Mapping[str, object], endpoint: str) -> str:
    if endpoint == "/v1/responses":
        direct = payload.get("output_text")
        if isinstance(direct, str) and direct.strip():
            return direct
        parts: list[str] = []
        for item in payload.get("output") or []:
            if not isinstance(item, Mapping):
                continue
            for content in item.get("content") or []:
                if isinstance(content, Mapping) and isinstance(content.get("text"), str):
                    parts.append(str(content["text"]))
        return "\n".join(parts)
    parts = []
    for choice in payload.get("choices") or []:
        if not isinstance(choice, Mapping):
            continue
        message = choice.get("message")
        if isinstance(message, Mapping) and isinstance(message.get("content"), str):
            parts.append(str(message["content"]))
    return "\n".join(parts)


def _extract_json_object(text: str) -> dict[str, object] | None:
    stripped = text.strip()
    if not stripped:
        return None
    candidates = [stripped]
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        candidates.append(stripped[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _request_triple(call: ExpectedProviderCall | GatewayCallEvent) -> tuple[str, str, str]:
    provider_request_id = (
        call.upstream_response_id
        if isinstance(call, GatewayCallEvent)
        else call.provider_request_id
    )
    structured_output_sha256 = call.structured_output_sha256
    if not provider_request_id:
        raise GatewayVerificationError("provider call is missing provider request id")
    if not structured_output_sha256:
        raise GatewayVerificationError("provider call is missing structured output hash")
    return (call.prompt_sha256, provider_request_id, structured_output_sha256)


def _optional_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _require_text(value, name)


def _event_from_public_dict(value: object) -> GatewayCallEvent:
    if not isinstance(value, Mapping):
        raise GatewayVerificationError("provider event must be an object")
    usage = value.get("usage")
    if not isinstance(usage, Mapping):
        raise GatewayVerificationError("provider event usage must be an object")
    http_status = value.get("http_status")
    if not isinstance(http_status, int) or isinstance(http_status, bool):
        raise GatewayVerificationError("provider event HTTP status is invalid")
    endpoint = _require_text(value.get("endpoint"), "endpoint")
    if endpoint not in _ALLOWED_ENDPOINTS:
        raise GatewayVerificationError("provider event endpoint is not allowed")
    structured_output_sha256 = value.get("structured_output_sha256")
    if structured_output_sha256 is not None:
        structured_output_sha256 = _require_sha256(
            structured_output_sha256,
            "structured_output_sha256",
        )
    return GatewayCallEvent(
        gateway_call_id=_require_text(value.get("gateway_call_id"), "gateway_call_id"),
        experiment_request_id=_require_text(
            value.get("experiment_request_id"),
            "experiment_request_id",
        ),
        experiment_request_sha256=_require_sha256(
            value.get("experiment_request_sha256"),
            "experiment_request_sha256",
        ),
        authority_id=_require_text(value.get("authority_id"), "authority_id"),
        endpoint=endpoint,
        model=_require_text(value.get("model"), "model"),
        client_request_id=_optional_text(
            value.get("client_request_id"),
            "client_request_id",
        ),
        request_body_sha256=_require_sha256(
            value.get("request_body_sha256"),
            "request_body_sha256",
        ),
        prompt_sha256=_require_sha256(value.get("prompt_sha256"), "prompt_sha256"),
        provider_request_id=_optional_text(
            value.get("provider_request_id"),
            "provider_request_id",
        ),
        upstream_response_id=_optional_text(
            value.get("upstream_response_id"),
            "upstream_response_id",
        ),
        structured_output_sha256=structured_output_sha256,
        usage_json=_canonical_bytes(dict(usage)).decode("utf-8"),
        http_status=http_status,
        started_at=_require_text(value.get("started_at"), "started_at"),
        completed_at=_require_text(value.get("completed_at"), "completed_at"),
        response_body_sha256=_require_sha256(
            value.get("response_body_sha256"),
            "response_body_sha256",
        ),
    )


def load_provider_gateway_event_artifact(
    path: Path,
    *,
    expected_owner_uid: int | None = None,
) -> ProviderGatewayEventArtifact:
    """Load an immutable gateway artifact without trusting caller metadata."""

    artifact_path = Path(path)
    try:
        metadata = os.lstat(artifact_path)
    except OSError as exc:
        raise GatewayVerificationError("provider event artifact is unavailable") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise GatewayVerificationError("provider event artifact must be a regular file")
    if metadata.st_mode & 0o777 != 0o600:
        raise GatewayVerificationError("provider event artifact mode must be 0600")
    if expected_owner_uid is not None and metadata.st_uid != expected_owner_uid:
        raise GatewayVerificationError("provider event artifact has the wrong owner")
    if metadata.st_size > 32 * 1024 * 1024:
        raise GatewayVerificationError("provider event artifact exceeds the size limit")
    try:
        content = artifact_path.read_bytes()
        payload = json.loads(content)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GatewayVerificationError("provider event artifact is invalid JSON") from exc
    if not isinstance(payload, Mapping):
        raise GatewayVerificationError("provider event artifact must be an object")
    if payload.get("schema_version") != 1:
        raise GatewayVerificationError("provider event artifact schema is unsupported")
    if payload.get("artifact_kind") != "hotpotqa_provider_gateway_events":
        raise GatewayVerificationError("provider event artifact kind is invalid")
    if payload.get("transport_scope") != "localhost_reverse_proxy_only":
        raise GatewayVerificationError("provider event artifact transport scope is invalid")
    if payload.get("os_isolation_attested") is not False:
        raise GatewayVerificationError("provider event artifact overclaims OS isolation")
    owner_uid = payload.get("gateway_owner_uid")
    max_call_count = payload.get("max_call_count")
    call_count = payload.get("call_count")
    if (
        not isinstance(owner_uid, int)
        or isinstance(owner_uid, bool)
        or owner_uid < 0
        or owner_uid != metadata.st_uid
    ):
        raise GatewayVerificationError("provider event artifact owner binding is invalid")
    if (
        not isinstance(max_call_count, int)
        or isinstance(max_call_count, bool)
        or max_call_count <= 0
    ):
        raise GatewayVerificationError("provider event artifact call limit is invalid")
    raw_events = payload.get("events")
    if not isinstance(raw_events, list):
        raise GatewayVerificationError("provider event artifact events are invalid")
    if (
        not isinstance(call_count, int)
        or isinstance(call_count, bool)
        or call_count != len(raw_events)
        or call_count > max_call_count
    ):
        raise GatewayVerificationError("provider event artifact call count is invalid")
    events = tuple(_event_from_public_dict(item) for item in raw_events)
    request_id = _require_text(payload.get("experiment_request_id"), "experiment_request_id")
    request_sha256 = _require_sha256(
        payload.get("experiment_request_sha256"),
        "experiment_request_sha256",
    )
    authority_id = _require_text(payload.get("authority_id"), "authority_id")
    expected_model = _require_text(payload.get("expected_model"), "expected_model")
    for event in events:
        if (
            event.experiment_request_id != request_id
            or event.experiment_request_sha256 != request_sha256
            or event.authority_id != authority_id
            or event.model != expected_model
        ):
            raise GatewayVerificationError(
                "provider event artifact contains an event with the wrong binding"
            )
    return ProviderGatewayEventArtifact(
        artifact_sha256=hashlib.sha256(content).hexdigest(),
        experiment_request_id=request_id,
        experiment_request_sha256=request_sha256,
        authority_id=authority_id,
        expected_model=expected_model,
        gateway_owner_uid=owner_uid,
        max_call_count=max_call_count,
        events=events,
    )


def verify_provider_gateway_events(
    *,
    events: Sequence[GatewayCallEvent],
    expected_calls: Sequence[ExpectedProviderCall],
    expected_model: str,
    experiment_request_id: str,
    experiment_request_sha256: str,
    authority_id: str,
    comparison_mode: Literal["sequence", "set"] = "sequence",
    expected_provider_attempts: int | None = None,
    retryable_http_statuses: Sequence[int] = (),
    max_provider_attempts_per_logical_call: int = 1,
) -> ProviderGatewayAttestation:
    """Verify provider calls and return a digest bound to the experiment authority.

    This verifies transport evidence only. It deliberately makes no claim about
    process users, credential separation, filesystem permissions, or OS sandboxing.
    """

    if comparison_mode not in {"sequence", "set"}:
        raise ValueError("comparison_mode must be 'sequence' or 'set'")
    model = _require_text(expected_model, "expected_model")
    request_id = _require_text(experiment_request_id, "experiment_request_id")
    request_sha256 = _require_sha256(experiment_request_sha256, "experiment_request_sha256")
    normalized_authority_id = _require_text(authority_id, "authority_id")
    observed = tuple(events)
    expected = tuple(expected_calls)
    expected_attempts = (
        len(expected)
        if expected_provider_attempts is None
        else expected_provider_attempts
    )
    if (
        isinstance(expected_attempts, bool)
        or not isinstance(expected_attempts, int)
        or expected_attempts < len(expected)
    ):
        raise ValueError("expected_provider_attempts is invalid")
    if (
        isinstance(max_provider_attempts_per_logical_call, bool)
        or not isinstance(max_provider_attempts_per_logical_call, int)
        or max_provider_attempts_per_logical_call <= 0
    ):
        raise ValueError("max_provider_attempts_per_logical_call is invalid")
    retryable_statuses = frozenset(int(value) for value in retryable_http_statuses)

    expected_triples = tuple(_request_triple(call) for call in expected)
    if len(set(expected_triples)) != len(expected_triples):
        raise GatewayVerificationError("expected provider calls contain a duplicate")
    if len(observed) != expected_attempts:
        raise GatewayVerificationError("provider event stream has extra or missing calls")

    call_ids = [event.gateway_call_id for event in observed]
    provider_ids = [
        event.upstream_response_id
        for event in observed
        if event.upstream_response_id
    ]
    if len(set(call_ids)) != len(call_ids) or len(set(provider_ids)) != len(provider_ids):
        raise GatewayVerificationError("provider event stream contains a duplicate call")

    successful_events: list[GatewayCallEvent] = []
    pending_retries: list[GatewayCallEvent] = []
    for event in observed:
        if event.experiment_request_id != request_id:
            raise GatewayVerificationError("event has the wrong experiment request id")
        if event.experiment_request_sha256 != request_sha256:
            raise GatewayVerificationError("event has the wrong experiment request hash")
        if event.authority_id != normalized_authority_id:
            raise GatewayVerificationError("event has the wrong authority id")
        if event.model != model:
            raise GatewayVerificationError("provider event has the wrong model")
        if 200 <= event.http_status < 300:
            try:
                usage = json.loads(event.usage_json)
            except json.JSONDecodeError as exc:
                raise GatewayVerificationError(
                    "provider event has invalid usage"
                ) from exc
            if not isinstance(usage, dict) or not usage:
                raise GatewayVerificationError("provider event is missing usage")
            if not event.upstream_response_id:
                raise GatewayVerificationError("provider event is missing response id")
            _request_triple(event)
            if pending_retries:
                if any(
                    failed.prompt_sha256 != event.prompt_sha256
                    for failed in pending_retries
                ):
                    raise GatewayVerificationError(
                        "provider retry prompt does not match the successful call"
                    )
                if len(pending_retries) + 1 > max_provider_attempts_per_logical_call:
                    raise GatewayVerificationError(
                        "provider retry exceeds the frozen attempt limit"
                    )
                pending_retries.clear()
            successful_events.append(event)
            continue
        if event.http_status not in retryable_statuses:
            raise GatewayVerificationError(
                "provider event has a non-2xx status that is not retryable by the frozen policy"
            )
        if event.structured_output_sha256 is not None:
            raise GatewayVerificationError(
                "failed provider retry unexpectedly contains structured output"
            )
        if pending_retries and pending_retries[-1].prompt_sha256 != event.prompt_sha256:
            raise GatewayVerificationError(
                "provider retry prompt changed before a successful call"
            )
        pending_retries.append(event)
        if len(pending_retries) >= max_provider_attempts_per_logical_call:
            raise GatewayVerificationError(
                "provider retry exceeds the frozen attempt limit"
            )
    if pending_retries:
        raise GatewayVerificationError("provider event stream ends in a terminal retry")
    if len(successful_events) != len(expected):
        raise GatewayVerificationError(
            "provider event stream has extra or missing successful calls"
        )

    observed_triples = tuple(_request_triple(event) for event in successful_events)
    if len(set(observed_triples)) != len(observed_triples):
        raise GatewayVerificationError("provider event stream contains a duplicate call")
    if comparison_mode == "sequence":
        matches = observed_triples == expected_triples
    else:
        matches = set(observed_triples) == set(expected_triples)
    if not matches:
        raise GatewayVerificationError("provider event stream does not match expected calls")

    attestation_payload = {
        "schema_version": 2,
        "experiment_request_id": request_id,
        "experiment_request_sha256": request_sha256,
        "authority_id": normalized_authority_id,
        "expected_model": model,
        "comparison_mode": comparison_mode,
        "expected_provider_attempts": expected_attempts,
        "max_provider_attempts_per_logical_call": (
            max_provider_attempts_per_logical_call
        ),
        "retryable_http_statuses": sorted(retryable_statuses),
        "retry_count": len(observed) - len(successful_events),
        "expected_calls": [asdict(call) for call in expected],
        "events": [event.to_public_dict() for event in observed],
    }
    return ProviderGatewayAttestation(
        attestation_sha256=canonical_json_sha256(attestation_payload),
        experiment_request_id=request_id,
        experiment_request_sha256=request_sha256,
        authority_id=normalized_authority_id,
        expected_model=model,
        call_count=len(observed),
        successful_call_count=len(successful_events),
        retry_count=len(observed) - len(successful_events),
        comparison_mode=comparison_mode,
    )


class HotpotQAProviderGateway:
    """Bounded localhost-only provider gateway with immutable audit events.

    The gateway creates transport-level evidence. Running it as root and writing
    a root-owned artifact does not itself isolate prediction and evaluation
    processes; callers must provide that OS-level boundary separately.
    """

    def __init__(
        self,
        *,
        upstream_base_url: str,
        upstream_api_key: str,
        expected_model: str,
        max_call_count: int,
        experiment_request_id: str,
        experiment_request_sha256: str,
        authority_id: str,
        expected_request_id_header: str | None = None,
        expected_request_id_prefix: str | None = None,
        artifact_owner_uid: int = 0,
        listen_port: int = 0,
    ) -> None:
        self._upstream_base_url = self._validate_upstream_url(upstream_base_url)
        self._upstream_api_key = _require_text(upstream_api_key, "upstream_api_key")
        self.expected_model = _require_text(expected_model, "expected_model")
        if not isinstance(max_call_count, int) or isinstance(max_call_count, bool):
            raise TypeError("max_call_count must be a positive integer")
        if max_call_count <= 0:
            raise ValueError("max_call_count must be a positive integer")
        self.max_call_count = max_call_count
        self.experiment_request_id = _require_text(experiment_request_id, "experiment_request_id")
        self.experiment_request_sha256 = _require_sha256(
            experiment_request_sha256, "experiment_request_sha256"
        )
        self.authority_id = _require_text(authority_id, "authority_id")
        if (
            expected_request_id_header is not None
            and _SAFE_HEADER_NAME.fullmatch(expected_request_id_header) is None
        ):
            raise ValueError("expected_request_id_header is invalid")
        if expected_request_id_prefix and not expected_request_id_header:
            raise ValueError("expected_request_id_prefix requires a header")
        self.expected_request_id_header = expected_request_id_header
        self.expected_request_id_prefix = expected_request_id_prefix
        if not isinstance(artifact_owner_uid, int) or artifact_owner_uid < 0:
            raise ValueError("artifact_owner_uid must be a non-negative integer")
        self.artifact_owner_uid = artifact_owner_uid
        if (
            not isinstance(listen_port, int)
            or isinstance(listen_port, bool)
            or not 0 <= listen_port <= 65_535
        ):
            raise ValueError("listen_port must be an integer from 0 through 65535")
        self.listen_port = listen_port

        capability = secrets.token_urlsafe(48)
        while capability == self._upstream_api_key:
            capability = secrets.token_urlsafe(48)
        self._capability_token = capability
        self._events: tuple[GatewayCallEvent, ...] = ()
        self._accepted_call_count = 0
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @staticmethod
    def _validate_upstream_url(value: object) -> str:
        normalized = _require_text(value, "upstream_base_url").rstrip("/")
        parts = urlsplit(normalized)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("upstream_base_url must be an HTTP(S) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("upstream_base_url cannot contain credentials, query, or fragment")
        return normalized

    @property
    def capability_token(self) -> str:
        return self._capability_token

    @property
    def events(self) -> tuple[GatewayCallEvent, ...]:
        with self._lock:
            return self._events

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("provider gateway is not running")
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __enter__(self) -> Self:
        if self._server is not None:
            raise RuntimeError("provider gateway is already running")
        if os.geteuid() != self.artifact_owner_uid:
            raise PermissionError("provider gateway requires the configured owner identity")
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                gateway._handle_post(self)

            def do_GET(self) -> None:
                gateway._send_json(self, 405, {"error": "method_not_allowed"})

            do_DELETE = do_GET
            do_HEAD = do_GET
            do_OPTIONS = do_GET
            do_PATCH = do_GET
            do_PUT = do_GET

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", self.listen_port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="hotpotqa-provider-gateway",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        server = self._server
        thread = self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        self._server = None
        self._thread = None

    def _reserve_call(self) -> str | None:
        with self._lock:
            if self._accepted_call_count >= self.max_call_count:
                return None
            self._accepted_call_count += 1
            return f"gateway-call-{self._accepted_call_count:06d}"

    def _record_event(self, event: GatewayCallEvent) -> None:
        with self._lock:
            self._events = (*self._events, event)

    @staticmethod
    def _send_json(
        handler: BaseHTTPRequestHandler,
        status: int,
        payload: Mapping[str, object],
    ) -> None:
        body = _canonical_bytes(payload)
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        if handler.command != "HEAD":
            handler.wfile.write(body)

    def _reject(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        error: str,
    ) -> None:
        self._send_json(handler, status, {"error": error})

    def _handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        if handler.path not in _ALLOWED_ENDPOINTS:
            self._reject(handler, 404, "not_found")
            return
        authorization = handler.headers.get("Authorization", "")
        expected_authorization = f"Bearer {self._capability_token}"
        if not hmac.compare_digest(authorization, expected_authorization):
            self._reject(handler, 401, "unauthorized")
            return
        content_type = handler.headers.get("Content-Type", "").split(";", 1)[0].strip()
        if content_type != "application/json":
            self._reject(handler, 415, "application_json_required")
            return
        if handler.headers.get("Transfer-Encoding"):
            self._reject(handler, 400, "transfer_encoding_not_supported")
            return
        try:
            content_length = int(handler.headers.get("Content-Length", ""))
        except ValueError:
            self._reject(handler, 400, "content_length_required")
            return
        if content_length <= 0 or content_length > _MAX_REQUEST_BYTES:
            self._reject(handler, 413, "invalid_content_length")
            return
        body = handler.rfile.read(content_length)
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._reject(handler, 400, "invalid_json")
            return
        if not isinstance(payload, dict):
            self._reject(handler, 422, "json_object_required")
            return
        if payload.get("model") != self.expected_model:
            self._reject(handler, 422, "unexpected_model")
            return
        if payload.get("stream", False) is not False:
            self._reject(handler, 422, "streaming_not_allowed")
            return
        client_request_id: str | None = None
        if self.expected_request_id_header:
            client_request_id = handler.headers.get(self.expected_request_id_header)
            request_id_is_valid = bool(client_request_id)
            if self.expected_request_id_prefix:
                request_id_is_valid = bool(
                    client_request_id
                    and client_request_id.startswith(self.expected_request_id_prefix)
                )
            if not request_id_is_valid:
                self._reject(handler, 422, "unexpected_request_id")
                return
        try:
            prompt = _extract_user_prompt(payload, handler.path)
        except (TypeError, ValueError):
            self._reject(handler, 422, "user_prompt_required")
            return
        gateway_call_id = self._reserve_call()
        if gateway_call_id is None:
            self._reject(handler, 429, "gateway_call_limit_reached")
            return

        started_at = _now()
        request_body_sha256 = canonical_json_sha256(payload)
        prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        status, response_headers, response_body = self._call_upstream(
            endpoint=handler.path,
            payload=payload,
            gateway_call_id=gateway_call_id,
            client_request_id=client_request_id,
        )
        completed_at = _now()
        provider_request_id = self._provider_request_id(response_headers)
        try:
            response_payload = json.loads(response_body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            response_payload = None
        upstream_response_id: str | None = None
        structured_output_sha256: str | None = None
        usage_json = "{}"
        if isinstance(response_payload, dict):
            if isinstance(response_payload.get("id"), str):
                upstream_response_id = str(response_payload["id"])
            structured_output = _extract_json_object(
                _provider_output_text(response_payload, handler.path)
            )
            if structured_output is not None:
                structured_output_sha256 = canonical_json_sha256(structured_output)
            safe_usage = _safe_usage(response_payload.get("usage"))
            if isinstance(safe_usage, dict):
                usage_json = _canonical_bytes(safe_usage).decode()
        event = GatewayCallEvent(
            gateway_call_id=gateway_call_id,
            experiment_request_id=self.experiment_request_id,
            experiment_request_sha256=self.experiment_request_sha256,
            authority_id=self.authority_id,
            endpoint=handler.path,
            model=self.expected_model,
            client_request_id=client_request_id,
            request_body_sha256=request_body_sha256,
            prompt_sha256=prompt_sha256,
            provider_request_id=provider_request_id,
            upstream_response_id=upstream_response_id,
            structured_output_sha256=structured_output_sha256,
            usage_json=usage_json,
            http_status=status,
            started_at=started_at,
            completed_at=completed_at,
            response_body_sha256=hashlib.sha256(response_body).hexdigest(),
        )
        self._record_event(event)
        safe_response = self._redact_secrets(response_body)
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(safe_response)))
        if provider_request_id:
            handler.send_header("X-Request-ID", provider_request_id)
        handler.end_headers()
        try:
            handler.wfile.write(safe_response)
        except (BrokenPipeError, ConnectionResetError):
            # The authority event is already durable in memory. A worker-side
            # timeout must not turn an accounted upstream attempt into a noisy
            # unhandled server exception.
            return

    def _upstream_url(self, endpoint: str) -> str:
        parts = urlsplit(self._upstream_base_url)
        base_path = parts.path.rstrip("/")
        suffix = endpoint
        if base_path.endswith("/v1") and endpoint.startswith("/v1/"):
            suffix = endpoint[3:]
        return urlunsplit((parts.scheme, parts.netloc, base_path + suffix, "", ""))

    def _call_upstream(
        self,
        *,
        endpoint: str,
        payload: Mapping[str, object],
        gateway_call_id: str,
        client_request_id: str | None,
    ) -> tuple[int, Mapping[str, str], bytes]:
        headers = {
            "Authorization": f"Bearer {self._upstream_api_key}",
            "Content-Type": "application/json",
            "X-GetInfo-Gateway-Call-ID": gateway_call_id,
        }
        if self.expected_request_id_header and client_request_id:
            headers[self.expected_request_id_header] = client_request_id
        request = Request(
            self._upstream_url(endpoint),
            data=_canonical_bytes(payload),
            method="POST",
            headers=headers,
        )
        try:
            with urlopen(request, timeout=300) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
                if len(body) > _MAX_RESPONSE_BYTES:
                    body = b'{"error":"upstream_response_too_large"}'
                    return 502, {"Content-Type": "application/json"}, body
                return response.status, dict(response.headers.items()), body
        except HTTPError as exc:
            body = exc.read(_MAX_RESPONSE_BYTES + 1)
            if len(body) > _MAX_RESPONSE_BYTES:
                body = b'{"error":"upstream_response_too_large"}'
            return exc.code, dict(exc.headers.items()), body
        except (OSError, URLError):
            return 502, {"Content-Type": "application/json"}, b'{"error":"upstream_unavailable"}'

    @staticmethod
    def _provider_request_id(headers: Mapping[str, str]) -> str | None:
        lowered = {key.lower(): value for key, value in headers.items()}
        for name in ("x-request-id", "openai-request-id", "request-id"):
            value = lowered.get(name)
            if value:
                return value
        return None

    def _redact_secrets(self, body: bytes) -> bytes:
        redacted = body
        for value in (self._upstream_api_key, self._capability_token):
            redacted = redacted.replace(value.encode(), b"[REDACTED]")
        return redacted

    def verify(
        self,
        expected_calls: Sequence[ExpectedProviderCall],
        *,
        events: Sequence[GatewayCallEvent] | None = None,
        comparison_mode: Literal["sequence", "set"] = "sequence",
        expected_provider_attempts: int | None = None,
        retryable_http_statuses: Sequence[int] = (),
        max_provider_attempts_per_logical_call: int = 1,
    ) -> ProviderGatewayAttestation:
        return verify_provider_gateway_events(
            events=self.events if events is None else tuple(events),
            expected_calls=tuple(expected_calls),
            expected_model=self.expected_model,
            experiment_request_id=self.experiment_request_id,
            experiment_request_sha256=self.experiment_request_sha256,
            authority_id=self.authority_id,
            comparison_mode=comparison_mode,
            expected_provider_attempts=expected_provider_attempts,
            retryable_http_statuses=retryable_http_statuses,
            max_provider_attempts_per_logical_call=(
                max_provider_attempts_per_logical_call
            ),
        )

    def export_events(self, path: Path) -> str:
        """Atomically create a non-overwritable authority-owned event artifact."""

        requested_path = Path(path)
        if requested_path.name in {"", ".", ".."}:
            raise ValueError("provider event artifact requires a file name")
        parent = requested_path.parent.resolve(strict=True)
        artifact_path = parent / requested_path.name
        if os.geteuid() != self.artifact_owner_uid:
            raise PermissionError("provider event artifact requires the configured owner identity")
        if parent.stat().st_uid != self.artifact_owner_uid:
            raise PermissionError("provider event artifact parent is not authority owned")
        if parent.stat().st_mode & 0o022:
            raise PermissionError("provider event artifact parent is writable by other users")
        if os.path.lexists(artifact_path):
            raise FileExistsError("provider event artifact is immutable and already exists")
        events = self.events
        payload = {
            "schema_version": 1,
            "artifact_kind": "hotpotqa_provider_gateway_events",
            "experiment_request_id": self.experiment_request_id,
            "experiment_request_sha256": self.experiment_request_sha256,
            "authority_id": self.authority_id,
            "expected_model": self.expected_model,
            "gateway_owner_uid": self.artifact_owner_uid,
            "max_call_count": self.max_call_count,
            "call_count": len(events),
            "transport_scope": "localhost_reverse_proxy_only",
            "os_isolation_attested": False,
            "exported_at": _now(),
            "events": [event.to_public_dict() for event in events],
        }
        artifact_bytes = _canonical_bytes(payload) + b"\n"
        for secret in (self._upstream_api_key, self._capability_token):
            if secret.encode() in artifact_bytes:
                raise ValueError("provider event artifact contains forbidden secret material")
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{artifact_path.name}.",
            dir=parent,
        )
        temporary_path = Path(temporary_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(artifact_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            if temporary_path.stat().st_uid != self.artifact_owner_uid:
                raise PermissionError("temporary provider event artifact has the wrong owner")
            try:
                os.link(temporary_path, artifact_path, follow_symlinks=False)
            except FileExistsError as exc:
                raise FileExistsError(
                    "provider event artifact is immutable and already exists"
                ) from exc
            temporary_path.unlink()
            directory_fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            temporary_path.unlink(missing_ok=True)
            raise
        stat_result = artifact_path.stat()
        if stat_result.st_uid != self.artifact_owner_uid or stat_result.st_mode & 0o777 != 0o600:
            raise PermissionError("provider event artifact ownership or mode is invalid")
        return hashlib.sha256(artifact_path.read_bytes()).hexdigest()


__all__ = [
    "ExpectedProviderCall",
    "GatewayCallEvent",
    "GatewayVerificationError",
    "HotpotQAProviderGateway",
    "ProviderGatewayAttestation",
    "ProviderGatewayEventArtifact",
    "canonical_json_sha256",
    "load_provider_gateway_event_artifact",
    "verify_provider_gateway_events",
]
