from __future__ import annotations

import socket

import pytest

from getinfo.collectors.common import (
    PublicURLSafetyError,
    fetch_public_url_bytes,
    validate_public_http_url,
)


@pytest.mark.parametrize(
    "url",
    (
        "http://127.0.0.1/admin",
        "http://[::1]/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.1.2.3/private",
        "http://localhost:8080/",
        "file:///etc/passwd",
    ),
)
def test_public_fetch_rejects_private_and_non_http_targets(url: str) -> None:
    with pytest.raises(PublicURLSafetyError):
        validate_public_http_url(url)


def test_public_fetch_rejects_dns_that_resolves_to_private_address(monkeypatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 443))
        ],
    )

    with pytest.raises(PublicURLSafetyError, match="non-public"):
        validate_public_http_url("https://research.example/document")


def test_public_fetch_enforces_response_byte_limit(monkeypatch) -> None:
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit=-1):
            return b"x" * 11

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    monkeypatch.setattr(
        "getinfo.collectors.common._public_urlopen",
        lambda *_args, **_kwargs: Response(),
    )

    with pytest.raises(PublicURLSafetyError, match="byte limit"):
        fetch_public_url_bytes("https://example.com/document", max_bytes=10)
