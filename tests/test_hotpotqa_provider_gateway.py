from __future__ import annotations

import hashlib
import json
import os
import socket
import threading
from dataclasses import FrozenInstanceError, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Self
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import getinfo.experiments.hotpotqa_provider_gateway as gateway_module
from getinfo.experiments.hotpotqa_provider_gateway import (
    ExpectedProviderCall,
    GatewayVerificationError,
    HotpotQAProviderGateway,
    canonical_json_sha256,
    load_provider_gateway_event_artifact,
)

MODEL = "gpt-5.6-sol"
REQUEST_ID = "hotpotqa-live-1"
REQUEST_SHA256 = "1" * 64
AUTHORITY_ID = "hotpotqa-authority-production_root-test"


class _FakeUpstream:
    def __init__(self, *, upstream_key: str) -> None:
        self.upstream_key = upstream_key
        self.requests: list[dict[str, object]] = []
        state = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                payload = json.loads(body)
                state.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "payload": payload,
                    }
                )
                number = len(state.requests)
                parsed_output = {
                    "answer": f"answer-{number}",
                    "answer_basis": "fixture evidence",
                }
                output_text = json.dumps(parsed_output, sort_keys=True)
                if self.path == "/v1/responses":
                    structured_output = [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": output_text}],
                        }
                    ]
                    response = {
                        "id": f"resp-{number}",
                        "output": structured_output,
                        "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
                        "debug_authorization": self.headers.get("Authorization"),
                    }
                else:
                    structured_output = [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": output_text},
                            "finish_reason": "stop",
                        }
                    ]
                    response = {
                        "id": f"chatcmpl-{number}",
                        "choices": structured_output,
                        "usage": {
                            "prompt_tokens": 7,
                            "completion_tokens": 3,
                            "total_tokens": 10,
                        },
                        "debug_authorization": self.headers.get("Authorization"),
                    }
                response_body = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response_body)))
                self.send_header("X-Request-ID", f"provider-request-{number}")
                self.end_headers()
                self.wfile.write(response_body)

            def log_message(self, format: str, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _post(
    gateway: HotpotQAProviderGateway,
    endpoint: str,
    payload: dict[str, object],
    *,
    token: str | None = None,
    request_id: str = "operator-call-1",
) -> tuple[int, dict[str, object], dict[str, str]]:
    request = Request(
        gateway.base_url + endpoint,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {token or gateway.capability_token}",
            "Content-Type": "application/json",
            "X-GetInfo-Request-ID": request_id,
        },
    )
    try:
        with urlopen(request, timeout=3) as response:
            return (
                response.status,
                json.loads(response.read()),
                dict(response.headers.items()),
            )
    except HTTPError as exc:
        return exc.code, json.loads(exc.read()), dict(exc.headers.items())


def _gateway(upstream: _FakeUpstream, *, max_call_count: int = 3) -> HotpotQAProviderGateway:
    return HotpotQAProviderGateway(
        upstream_base_url=upstream.base_url,
        upstream_api_key=upstream.upstream_key,
        expected_model=MODEL,
        max_call_count=max_call_count,
        experiment_request_id=REQUEST_ID,
        experiment_request_sha256=REQUEST_SHA256,
        authority_id=AUTHORITY_ID,
        expected_request_id_header="X-GetInfo-Request-ID",
        expected_request_id_prefix="operator-call-",
        artifact_owner_uid=os.geteuid(),
    )


def test_exact_two_endpoint_sequence_proxies_records_and_verifies(tmp_path: Path) -> None:
    upstream_key = "upstream-secret-do-not-leak"
    with _FakeUpstream(upstream_key=upstream_key) as upstream, _gateway(upstream) as gateway:
        capability = gateway.capability_token
        first_status, first_body, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "first prompt", "stream": False},
        )
        second_status, second_body, _ = _post(
            gateway,
            "/v1/chat/completions",
            {
                "model": MODEL,
                "messages": [{"role": "user", "content": "second prompt"}],
                "stream": False,
            },
            request_id="operator-call-2",
        )

        assert first_status == second_status == 200
        assert upstream.requests[0]["authorization"] == f"Bearer {upstream_key}"
        assert upstream.requests[1]["authorization"] == f"Bearer {upstream_key}"
        assert upstream_key not in json.dumps(first_body)
        assert capability not in json.dumps(first_body)
        events = gateway.events

        assert isinstance(events, tuple)
        assert [event.endpoint for event in events] == [
            "/v1/responses",
            "/v1/chat/completions",
        ]
        assert all(event.model == MODEL for event in events)
        assert [event.provider_request_id for event in events] == [
            "provider-request-1",
            "provider-request-2",
        ]
        assert [event.upstream_response_id for event in events] == ["resp-1", "chatcmpl-2"]
        assert events[0].prompt_sha256 == hashlib.sha256(b"first prompt").hexdigest()
        assert events[1].prompt_sha256 == hashlib.sha256(b"second prompt").hexdigest()
        assert events[0].structured_output_sha256 == canonical_json_sha256(
            {"answer": "answer-1", "answer_basis": "fixture evidence"}
        )
        assert events[1].structured_output_sha256 == canonical_json_sha256(
            {"answer": "answer-2", "answer_basis": "fixture evidence"}
        )
        assert all(json.loads(event.usage_json)["total_tokens"] == 10 for event in events)
        assert all(event.experiment_request_id == REQUEST_ID for event in events)
        assert all(event.experiment_request_sha256 == REQUEST_SHA256 for event in events)
        assert all(event.authority_id == AUTHORITY_ID for event in events)

        expected = tuple(
            ExpectedProviderCall(
                prompt_sha256=event.prompt_sha256,
                provider_request_id=str(event.upstream_response_id),
                structured_output_sha256=event.structured_output_sha256,
            )
            for event in events
        )
        attestation = gateway.verify(expected)
        artifact = tmp_path / "authority" / "provider-events.json"
        artifact.parent.mkdir(mode=0o700)
        artifact_sha256 = gateway.export_events(artifact)

    assert len(attestation.attestation_sha256) == 64
    assert attestation.call_count == 2
    assert attestation.experiment_request_id == REQUEST_ID
    assert artifact_sha256 == hashlib.sha256(artifact.read_bytes()).hexdigest()
    exported = artifact.read_text()
    exported_payload = json.loads(exported)
    assert upstream_key not in exported
    assert capability not in exported
    assert "first prompt" not in exported
    assert "second prompt" not in exported
    assert "answer-1" not in exported
    assert "answer-2" not in exported
    assert "authorization" not in exported.lower()
    assert exported_payload["gateway_owner_uid"] == os.geteuid()
    assert exported_payload["transport_scope"] == "localhost_reverse_proxy_only"
    assert exported_payload["os_isolation_attested"] is False
    assert artifact.stat().st_mode & 0o777 == 0o600


def test_wrong_capability_is_rejected_without_reaching_upstream() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(upstream) as gateway:
        status, body, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
            token="wrong-capability",
        )

        assert status == 401
        assert body == {"error": "unauthorized"}
        assert upstream.requests == []
        assert gateway.events == ()


def test_wrong_model_streaming_request_id_and_call_limit_are_rejected() -> None:
    with (
        _FakeUpstream(upstream_key="upstream-key") as upstream,
        _gateway(upstream, max_call_count=1) as gateway,
    ):
        wrong_model, _, _ = _post(
            gateway,
            "/v1/responses",
            {"model": "gpt-5.3-codex-spark", "input": "prompt", "stream": False},
        )
        streaming, _, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": True},
        )
        wrong_request_id, _, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
            request_id="unbound-request",
        )
        accepted, _, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
        )
        over_limit, _, _ = _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "another", "stream": False},
            request_id="operator-call-2",
        )

        assert wrong_model == 422
        assert streaming == 422
        assert wrong_request_id == 422
        assert accepted == 200
        assert over_limit == 429
        assert len(upstream.requests) == 1
        assert len(gateway.events) == 1


def test_configured_request_id_header_is_required_even_without_prefix() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream:
        gateway = HotpotQAProviderGateway(
            upstream_base_url=upstream.base_url,
            upstream_api_key=upstream.upstream_key,
            expected_model=MODEL,
            max_call_count=1,
            experiment_request_id=REQUEST_ID,
            experiment_request_sha256=REQUEST_SHA256,
            authority_id=AUTHORITY_ID,
            expected_request_id_header="X-GetInfo-Request-ID",
            artifact_owner_uid=os.geteuid(),
        )
        with gateway:
            request = Request(
                gateway.base_url + "/v1/responses",
                data=json.dumps({"model": MODEL, "input": "prompt", "stream": False}).encode(),
                method="POST",
                headers={
                    "Authorization": f"Bearer {gateway.capability_token}",
                    "Content-Type": "application/json",
                },
            )
            with pytest.raises(HTTPError) as exc_info:
                urlopen(request, timeout=3)

            assert exc_info.value.code == 422
            assert json.loads(exc_info.value.read()) == {"error": "unexpected_request_id"}
            assert upstream.requests == []
            assert gateway.events == ()


def test_gateway_refuses_to_start_under_the_wrong_process_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream:
        gateway = _gateway(upstream)
        monkeypatch.setattr(gateway_module.os, "geteuid", lambda: os.getuid() + 1)

        with pytest.raises(PermissionError, match="configured owner identity"):
            gateway.__enter__()


def test_only_two_post_endpoints_are_available() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(upstream) as gateway:
        unsupported, _, _ = _post(
            gateway,
            "/v1/models",
            {"model": MODEL, "input": "prompt", "stream": False},
        )
        get_request = Request(
            gateway.base_url + "/v1/responses",
            method="GET",
            headers={"Authorization": f"Bearer {gateway.capability_token}"},
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(get_request, timeout=3)

        assert unsupported == 404
        assert exc_info.value.code == 405
        assert upstream.requests == []


def test_verifier_rejects_extra_missing_duplicate_and_wrong_event_properties() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(upstream) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "first", "stream": False},
        )
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "second", "stream": False},
            request_id="operator-call-2",
        )
        events = gateway.events
        expected = tuple(
            ExpectedProviderCall(
                prompt_sha256=event.prompt_sha256,
                provider_request_id=str(event.upstream_response_id),
                structured_output_sha256=event.structured_output_sha256,
            )
            for event in events
        )

        with pytest.raises(GatewayVerificationError, match="extra or missing"):
            gateway.verify(expected[:1])
        with pytest.raises(GatewayVerificationError, match="duplicate"):
            gateway.verify((expected[0], expected[0]))
        with pytest.raises(GatewayVerificationError, match="does not match"):
            gateway.verify(tuple(reversed(expected)))
        set_attestation = gateway.verify(tuple(reversed(expected)), comparison_mode="set")
        assert set_attestation.comparison_mode == "set"
        header_optional = gateway.verify(
            expected,
            events=(replace(events[0], provider_request_id=None), events[1]),
        )
        assert header_optional.call_count == 2
        with pytest.raises(GatewayVerificationError, match="wrong model"):
            gateway.verify(expected, events=(replace(events[0], model="other"), events[1]))
        with pytest.raises(GatewayVerificationError, match="non-2xx"):
            gateway.verify(expected, events=(replace(events[0], http_status=500), events[1]))
        with pytest.raises(GatewayVerificationError, match="missing usage"):
            gateway.verify(expected, events=(replace(events[0], usage_json="{}"), events[1]))
        with pytest.raises(GatewayVerificationError, match="missing response id"):
            gateway.verify(
                expected,
                events=(replace(events[0], upstream_response_id=None), events[1]),
            )


def test_verifier_accepts_only_accounted_retry_then_matching_success() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(
        upstream
    ) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "retry prompt", "stream": False},
        )
        success = gateway.events[0]
        failed = replace(
            success,
            gateway_call_id="gateway-call-retry-failed",
            upstream_response_id=None,
            provider_request_id=None,
            structured_output_sha256=None,
            usage_json="{}",
            http_status=500,
            response_body_sha256="f" * 64,
        )
        expected = (
            ExpectedProviderCall(
                prompt_sha256=success.prompt_sha256,
                provider_request_id=str(success.upstream_response_id),
                structured_output_sha256=str(success.structured_output_sha256),
            ),
        )

        attestation = gateway.verify(
            expected,
            events=(failed, success),
            comparison_mode="set",
            expected_provider_attempts=2,
            retryable_http_statuses=(408, 429, 500, 502, 503, 504),
            max_provider_attempts_per_logical_call=2,
        )

        assert attestation.call_count == 2
        assert attestation.successful_call_count == 1
        assert attestation.retry_count == 1

        with pytest.raises(GatewayVerificationError, match="not retryable"):
            gateway.verify(
                expected,
                events=(replace(failed, http_status=501), success),
                expected_provider_attempts=2,
                retryable_http_statuses=(500,),
                max_provider_attempts_per_logical_call=2,
            )
        with pytest.raises(GatewayVerificationError, match="terminal retry"):
            gateway.verify(
                expected,
                events=(failed,),
                expected_provider_attempts=1,
                retryable_http_statuses=(500,),
                max_provider_attempts_per_logical_call=2,
            )
        with pytest.raises(GatewayVerificationError, match="prompt"):
            gateway.verify(
                expected,
                events=(replace(failed, prompt_sha256="a" * 64), success),
                expected_provider_attempts=2,
                retryable_http_statuses=(500,),
                max_provider_attempts_per_logical_call=2,
            )


def test_event_and_export_are_immutable(tmp_path: Path) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(upstream) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
        )
        event = gateway.events[0]
        with pytest.raises(FrozenInstanceError):
            event.model = "changed"  # type: ignore[misc]

        artifact = tmp_path / "authority" / "events.json"
        artifact.parent.mkdir(mode=0o700)
        gateway.export_events(artifact)
        original = artifact.read_bytes()
        with pytest.raises(FileExistsError, match="immutable"):
            gateway.export_events(artifact)

    assert artifact.read_bytes() == original


def test_exported_event_artifact_round_trips_without_prompt_or_answer(
    tmp_path: Path,
) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(
        upstream
    ) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "private prompt", "stream": False},
        )
        artifact = tmp_path / "authority" / "events.json"
        artifact.parent.mkdir(mode=0o700)
        artifact_sha256 = gateway.export_events(artifact)

    loaded = load_provider_gateway_event_artifact(
        artifact,
        expected_owner_uid=os.geteuid(),
    )

    assert loaded.artifact_sha256 == artifact_sha256
    assert loaded.experiment_request_id == REQUEST_ID
    assert loaded.experiment_request_sha256 == REQUEST_SHA256
    assert loaded.authority_id == AUTHORITY_ID
    assert loaded.expected_model == MODEL
    assert loaded.max_call_count == 3
    assert loaded.events[0] == gateway.events[0]
    serialized = artifact.read_text(encoding="utf-8")
    assert "private prompt" not in serialized
    assert "answer-1" not in serialized


def test_event_artifact_loader_rejects_count_tampering_and_symlinks(
    tmp_path: Path,
) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(
        upstream
    ) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
        )
        artifact = tmp_path / "authority" / "events.json"
        artifact.parent.mkdir(mode=0o700)
        gateway.export_events(artifact)

    payload = json.loads(artifact.read_text(encoding="utf-8"))
    payload["call_count"] = 2
    artifact.chmod(0o600)
    artifact.write_text(json.dumps(payload), encoding="utf-8")
    artifact.chmod(0o600)
    with pytest.raises(GatewayVerificationError, match="call count"):
        load_provider_gateway_event_artifact(
            artifact,
            expected_owner_uid=os.geteuid(),
        )

    artifact.unlink()
    target = tmp_path / "real-events.json"
    target.write_text("{}", encoding="utf-8")
    target.chmod(0o600)
    artifact.symlink_to(target)
    with pytest.raises(GatewayVerificationError, match="regular file"):
        load_provider_gateway_event_artifact(
            artifact,
            expected_owner_uid=os.geteuid(),
        )


def test_export_rejects_a_broken_symlink_target(tmp_path: Path) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream, _gateway(upstream) as gateway:
        _post(
            gateway,
            "/v1/responses",
            {"model": MODEL, "input": "prompt", "stream": False},
        )
        authority_root = tmp_path / "authority"
        authority_root.mkdir(mode=0o700)
        redirected_target = authority_root / "redirected.json"
        artifact_link = authority_root / "events.json"
        artifact_link.symlink_to(redirected_target)

        with pytest.raises(FileExistsError, match="immutable"):
            gateway.export_events(artifact_link)

    assert not redirected_target.exists()


def test_context_manager_shuts_down_server() -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream:
        gateway = _gateway(upstream)
        with gateway:
            base_url = gateway.base_url
            assert gateway.is_running

        assert not gateway.is_running
        request = Request(
            base_url + "/v1/responses",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(OSError):
            urlopen(request, timeout=0.2)


def test_gateway_can_bind_a_frozen_loopback_port() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])

    with _FakeUpstream(upstream_key="upstream-key") as upstream:
        gateway = HotpotQAProviderGateway(
            upstream_base_url=upstream.base_url,
            upstream_api_key=upstream.upstream_key,
            expected_model=MODEL,
            max_call_count=1,
            experiment_request_id=REQUEST_ID,
            experiment_request_sha256=REQUEST_SHA256,
            authority_id=AUTHORITY_ID,
            artifact_owner_uid=os.geteuid(),
            listen_port=port,
        )
        with gateway:
            assert gateway.base_url == f"http://127.0.0.1:{port}"


@pytest.mark.parametrize("port", (-1, 65_536, True))
def test_gateway_rejects_invalid_listen_port(port: object) -> None:
    with _FakeUpstream(upstream_key="upstream-key") as upstream:
        with pytest.raises(ValueError, match="listen_port"):
            HotpotQAProviderGateway(
                upstream_base_url=upstream.base_url,
                upstream_api_key=upstream.upstream_key,
                expected_model=MODEL,
                max_call_count=1,
                experiment_request_id=REQUEST_ID,
                experiment_request_sha256=REQUEST_SHA256,
                authority_id=AUTHORITY_ID,
                artifact_owner_uid=os.geteuid(),
                listen_port=port,  # type: ignore[arg-type]
            )
