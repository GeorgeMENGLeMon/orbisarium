"""Bounded public fetches, with DNS pinning and per-redirect address validation."""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from getinfo.collectors.common import validate_public_http_url


@dataclass
class Response:
    url: str
    payload: bytes
    content_type: str


def fetch(url: str, *, max_bytes=5_000_000, deadline_seconds=30) -> Response:
    deadline = time.monotonic() + deadline_seconds
    for _ in range(5):
        url = validate_public_http_url(url)
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
        if port not in (80, 443):
            raise ValueError("Only public HTTP(S) ports are supported")
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise ValueError("Non-public destination")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Fetch deadline exceeded")
        # Connect to the validated IP, not a second DNS lookup (rebinding protection).
        sock = socket.create_connection((addresses[0][4][0], port), timeout=min(10, remaining))
        conn = http.client.HTTPConnection(host, port, timeout=min(10, remaining))
        try:
            if parsed.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn.sock = sock
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            conn.request(
                "GET",
                path,
                headers={
                    "User-Agent": "GetInformation-Reader/0.1",
                    "Accept-Encoding": "identity",
                    "Accept": "text/html,application/rss+xml,application/atom+xml,application/xml;q=0.9",
                },
            )
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise ValueError("Redirect without location")
                url = urljoin(url, location)
                continue
            if not 200 <= response.status < 300:
                raise ValueError(f"HTTP {response.status}")
            length = response.getheader("Content-Length")
            if length and int(length) > max_bytes:
                raise ValueError("Response too large")
            if response.getheader("Content-Encoding", "identity") != "identity":
                raise ValueError("Unsupported compressed response")
            chunks, size = [], 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Fetch deadline exceeded")
                sock.settimeout(min(10, remaining))
                chunk = response.read1(min(65536, max_bytes + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("Response too large")
            if length is not None and size != int(length):
                raise ValueError("Incomplete HTTP response: Content-Length mismatch")
            return Response(url, b"".join(chunks), response.getheader("Content-Type", ""))
        finally:
            conn.close()
            sock.close()
    raise ValueError("Too many redirects")
