"""Bounded public fetches, with DNS pinning and per-redirect address validation."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import ssl
import time
import urllib.request
import zlib
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode, urljoin, urlsplit

from getinfo.collectors.common import validate_public_http_url


@dataclass
class Response:
    url: str
    payload: bytes
    content_type: str


class FetchError(ValueError):
    """A safe public-fetch failure with the failing transport phase attached."""

    def __init__(self, phase: str, message: str):
        self.phase = phase
        super().__init__(f"{phase}: {message}")


def _local_proxy(parsed, override: str | None) -> tuple[str, int] | None:
    # Proxy configuration belongs to the host, never to a source or fetched page.
    if override is None:
        if "GETINFO_PUBLIC_HTTP_PROXY" in os.environ:
            override = os.environ["GETINFO_PUBLIC_HTTP_PROXY"]
        elif urllib.request.proxy_bypass(parsed.hostname):
            return None
        else:
            override = urllib.request.getproxies().get(parsed.scheme, "")
    if not override:
        return None
    proxy = urlsplit(override)
    if (proxy.scheme != "http" or proxy.username or proxy.password
            or proxy.path not in ("", "/") or proxy.query or proxy.fragment):
        raise ValueError("Only a credential-free loopback HTTP proxy is supported")
    try:
        address = ipaddress.ip_address(proxy.hostname or "")
        port = proxy.port
    except ValueError as exc:
        raise ValueError("Proxy must use a literal loopback IP and explicit port") from exc
    if not address.is_loopback or port is None or not 1 <= port <= 65535:
        raise ValueError("Proxy must use a literal loopback IP and explicit port")
    return str(address), port


def _timeout(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Fetch deadline exceeded")
    return min(10, remaining)


def _decode_payload(payload: bytes, encoding: str, max_bytes: int) -> bytes:
    if encoding == "identity":
        return payload
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        decoded = decoder.decompress(payload, max_bytes + 1)
    except zlib.error as exc:
        raise ValueError("Invalid gzip response") from exc
    if len(decoded) > max_bytes or decoder.unconsumed_tail:
        raise ValueError("Decoded response too large")
    if not decoder.eof or decoder.unused_data:
        raise ValueError("Incomplete or concatenated gzip response")
    return decoded


def _public_dns_query(host: str, deadline: float, proxy_url: str | None) -> dict:
    # Opt-in host configuration, not a resolver URL supplied by a page or user input.
    response = fetch(
        "https://dns.google/resolve?" + urlencode({"name": host, "type": "A"}),
        max_bytes=32_000, deadline_seconds=_timeout(deadline), proxy_url=proxy_url,
        dns_mode="system",
    )
    return json.loads(response.payload)


def _public_dns_ips(host: str, deadline: float, proxy_url: str | None) -> list[str]:
    answer = _public_dns_query(host, deadline, proxy_url)
    questions = answer.get("Question", [])
    if answer.get("Status") != 0 or not any(
        q.get("type") == 1 and str(q.get("name", "")).rstrip(".").casefold() == host.casefold()
        for q in questions
    ):
        raise ValueError("Public DNS failed or returned a different question")
    ips = [str(a.get("data", "")) for a in answer.get("Answer", []) if a.get("type") == 1]
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("Public DNS has no exclusively public addresses")
    return list(dict.fromkeys(ips))


def fetch(
    url: str, *, max_bytes=5_000_000, deadline_seconds=30, proxy_url: str | None = None,
    dns_mode: str | None = None, redirect_policy: Callable[[str], None] | None = None,
    trusted_proxy_hosts: frozenset[str] = frozenset(),
) -> Response:
    """Use the configured local proxy, or pinned direct TCP when none is configured.

    An empty proxy override forces direct transport. Failures never trigger an
    alternate route that could hide a login wall, access denial or proxy outage.
    """
    if max_bytes <= 0 or deadline_seconds <= 0:
        raise ValueError("Fetch byte and time limits must be positive")
    dns_mode = dns_mode or os.environ.get("GETINFO_PUBLIC_DNS_MODE", "system")
    if dns_mode not in {"system", "google"}:
        raise ValueError("DNS mode must be system or google")
    deadline = time.monotonic() + deadline_seconds
    for _ in range(5):
        conn, sock, phase = None, None, "dns_policy"
        try:
            url = validate_public_http_url(url)
            parsed = urlsplit(url)
            host, port = parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
            if port not in (80, 443):
                raise ValueError("Only public HTTP(S) ports are supported")
            phase = "dns"
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                raise ValueError("Non-public destination")
            pinned_ip = addresses[0][4][0]
            if dns_mode == "google" and host != "dns.google":
                phase = "public_dns"
                pinned_ip = _public_dns_ips(host, deadline, proxy_url)[0]
            phase = "proxy_policy"
            proxy = _local_proxy(parsed, proxy_url)
            if proxy:
                conn = http.client.HTTPConnection(*proxy, timeout=_timeout(deadline))
                phase = "proxy_connect"
                if parsed.scheme == "https":
                    # Only a caller with an explicit fixed-origin policy may delegate
                    # resolution to a trusted local proxy. Generic imports stay pinned.
                    tunnel = host if host in trusted_proxy_hosts else pinned_ip
                    conn.set_tunnel(tunnel, port, headers={"Host": f"{host}:{port}"})
                conn.connect()
                sock = conn.sock
            else:
                phase = "tcp_connect"
                # Pin TCP and CONNECT to the checked IP, retaining Host and TLS SNI.
                sock = socket.create_connection((pinned_ip, port), timeout=_timeout(deadline))
                conn = http.client.HTTPConnection(host, port, timeout=_timeout(deadline))
            if parsed.scheme == "https":
                phase = "tls"
                sock.settimeout(_timeout(deadline))
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn.sock = sock
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            if proxy and parsed.scheme == "http":
                address = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
                path = f"http://{address}:{port}{path}"
            phase = "request"
            sock.settimeout(_timeout(deadline))
            conn.request(
                "GET",
                path,
                headers={
                    "User-Agent": "GetInformation-Reader/0.1",
                    "Host": parsed.netloc,
                    "Accept-Encoding": "identity",
                    "Accept": "text/html,application/json,text/plain,application/rss+xml,application/atom+xml,application/xml;q=0.9",
                },
            )
            phase = "response_headers"
            sock.settimeout(_timeout(deadline))
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise ValueError("Redirect without location")
                destination = urljoin(url, location)
                if redirect_policy is not None:
                    phase = "redirect_policy"
                    redirect_policy(destination)
                url = destination
                continue
            if response.status == 206:
                raise ValueError("Unexpected partial HTTP 206 response")
            if not 200 <= response.status < 300:
                raise ValueError(f"HTTP {response.status}")
            length = response.getheader("Content-Length")
            if length and int(length) > max_bytes:
                raise ValueError("Response too large")
            encoding = response.getheader("Content-Encoding", "identity").strip().lower()
            if encoding not in ("identity", "gzip"):
                raise ValueError("Unsupported compressed response")
            phase = "response_body"
            chunks, size = [], 0
            while True:
                sock.settimeout(_timeout(deadline))
                chunk = response.read1(min(65536, max_bytes + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("Response too large")
            if length is not None and size != int(length):
                raise ValueError("Incomplete HTTP response: Content-Length mismatch")
            phase = "response_decode"
            payload = _decode_payload(b"".join(chunks), encoding, max_bytes)
            return Response(url, payload, response.getheader("Content-Type", ""))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise FetchError(phase, str(exc)) from exc
        finally:
            if conn is not None:
                conn.close()
            if sock is not None:
                sock.close()
    raise FetchError("redirect", "Too many redirects")
