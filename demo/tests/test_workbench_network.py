from __future__ import annotations

import socket
import urllib.request
import gzip

import pytest

from getinfo.workbench import network


class Sock:
    def __init__(self):
        self.closed = False

    def settimeout(self, value):
        pass

    def close(self):
        self.closed = True


class Response:
    status = 200

    def __init__(self):
        self.payload = [b"article", b""]
        self.headers = {"Content-Type": "text/html", "Content-Length": "7"}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read1(self, count):
        return self.payload.pop(0)


@pytest.fixture
def transport(monkeypatch):
    connections, dialled, tls_hosts = [], [], []
    replies = [Response()]

    class Connection:
        def __init__(self, host, port, **kwargs):
            self.host, self.port, self.sock = host, port, None
            self.tunnel, self.requests, self.closed = None, [], False
            connections.append(self)

        def set_tunnel(self, host, port, headers):
            self.tunnel = (host, port, headers)

        def connect(self):
            self.sock = Sock()

        def request(self, method, target, headers):
            self.requests.append((method, target, headers))

        def getresponse(self):
            return replies.pop(0)

        def close(self):
            self.closed = True
            if self.sock:
                self.sock.close()

    class TLS:
        def wrap_socket(self, sock, *, server_hostname):
            tls_hosts.append(server_hostname)
            return sock

    def addresses(host, port, **kwargs):
        ip = "127.0.0.1" if host in {"127.0.0.1", "private.example"} else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    def dial(address, **kwargs):
        dialled.append(address)
        return Sock()

    monkeypatch.setattr(network.socket, "getaddrinfo", addresses)
    monkeypatch.setattr(network.socket, "create_connection", dial)
    monkeypatch.setattr(network.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(network.ssl, "create_default_context", lambda: TLS())
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.delenv("GETINFO_PUBLIC_HTTP_PROXY", raising=False)
    return connections, dialled, tls_hosts, replies


def test_uses_configured_local_system_proxy_and_pins_https_destination(transport, monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:6850"})
    connections, dialled, tls_hosts, _ = transport
    result = network.fetch("https://public.example/article")
    conn = connections[0]
    assert (conn.host, conn.port) == ("127.0.0.1", 6850)
    assert conn.tunnel[:2] == ("93.184.216.34", 443)
    assert conn.requests[0][2]["Host"] == "public.example"
    assert tls_hosts == ["public.example"]
    assert result.payload == b"article"
    assert conn.closed and not dialled


def test_empty_override_disables_system_proxy(transport, monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:6850"})
    connections, dialled, _, _ = transport
    network.fetch("https://public.example/article", proxy_url="")
    assert dialled == [("93.184.216.34", 443)]
    assert connections[0].tunnel is None


@pytest.mark.parametrize("url", [
    "https://api.github.com/repos/openai/openai-cookbook/commits/main",
    "https://dns.google/resolve?name=public.example&type=A",
])
def test_public_json_endpoint_negotiates_json_without_authentication(transport, monkeypatch, url):
    reply = transport[3][0]
    payload = b'{"sha":"revision"}'
    reply.payload = [payload, b""]
    reply.headers = {"Content-Type": "application/json", "Content-Length": str(len(payload))}

    def negotiated_response(conn):
        response = transport[3].pop(0)
        if "application/json" not in conn.requests[0][2]["Accept"].split(","):
            response.status = 415
        return response

    monkeypatch.setattr(network.http.client.HTTPConnection, "getresponse", negotiated_response)
    result = network.fetch(url, dns_mode="system")
    headers = transport[0][0].requests[0][2]
    assert result.payload == payload and result.content_type == "application/json"
    assert "Authorization" not in headers and "Cookie" not in headers
    assert headers["User-Agent"] == "GetInformation-Reader/0.1"
    assert "text/html" in headers["Accept"] and "application/rss+xml" in headers["Accept"]


def test_explicit_public_dns_keeps_pinned_ip_and_original_tls_host(transport, monkeypatch):
    monkeypatch.setattr(network, "_public_dns_ips", lambda *a, **kw: ["216.239.34.21"])
    network.fetch("https://public.example/article", dns_mode="google")
    assert transport[1] == [("216.239.34.21", 443)]
    assert transport[2] == ["public.example"]


@pytest.mark.parametrize("answer", ["127.0.0.1", "10.0.0.1", "169.254.169.254"])
def test_public_dns_answer_rejects_non_global_address(monkeypatch, answer):
    monkeypatch.setattr(network, "_public_dns_query", lambda *a, **kw: {
        "Status": 0, "Question": [{"name": "public.example.", "type": 1}],
        "Answer": [{"type": 1, "data": answer}]})
    with pytest.raises(ValueError, match="public"):
        network._public_dns_ips("public.example", 1e10, None)


def test_public_dns_error_does_not_fall_back_to_system(transport, monkeypatch):
    def denied(*a, **kw):
        raise ValueError("Public DNS failed")
    monkeypatch.setattr(network, "_public_dns_ips", denied)
    with pytest.raises(network.FetchError):
        network.fetch("https://public.example/article", dns_mode="google")
    assert not transport[0] and not transport[1]


def test_public_dns_does_not_override_private_url_guard(transport):
    with pytest.raises(network.FetchError):
        network.fetch("https://private.example/secret", dns_mode="google")
    assert not transport[0]


def test_http_proxy_requests_pinned_absolute_url_with_original_host(transport):
    connections, _, _, _ = transport
    network.fetch("http://public.example/article?q=1", proxy_url="http://127.0.0.1:6850")
    conn = connections[0]
    assert conn.requests[0][1] == "http://93.184.216.34:80/article?q=1"
    assert conn.requests[0][2]["Host"] == "public.example"


@pytest.mark.parametrize("proxy", ["http://proxy.example:6850", "http://192.168.1.2:6850",
                                   "socks5://127.0.0.1:6850", "http://user:secret@127.0.0.1:6850",
                                   "http://127.0.0.1:6850/path", "http://127.0.0.1:6850?token=secret",
                                   "http://127.0.0.1", "http://127.0.0.1:0"])
def test_proxy_config_rejects_remote_credentials_and_non_http_forms(transport, proxy):
    with pytest.raises(ValueError) as caught:
        network.fetch("https://public.example/article", proxy_url=proxy)
    assert not transport[0] and not transport[1]
    assert "secret" not in str(caught.value)


def test_environment_override_uses_only_trusted_local_proxy(transport, monkeypatch):
    monkeypatch.setenv("GETINFO_PUBLIC_HTTP_PROXY", "http://127.0.0.1:7000")
    network.fetch("https://public.example/article")
    assert transport[0][0].port == 7000


def test_private_source_stays_blocked_with_valid_proxy(transport):
    with pytest.raises(ValueError):
        network.fetch("https://private.example/secret", proxy_url="http://127.0.0.1:6850")
    assert not transport[0] and not transport[1]


def test_proxy_redirect_cannot_reach_private_source(transport):
    replies = transport[3]
    replies[0].status = 302
    replies[0].headers["Location"] = "https://private.example/admin"
    with pytest.raises(ValueError):
        network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert len(transport[0]) == 1 and transport[0][0].closed


def test_host_redirect_policy_runs_before_any_redirect_destination_fetch(transport):
    transport[3][0].status = 302
    transport[3][0].headers["Location"] = "https://another-public.example/forbidden"
    checked = []
    def deny(url):
        checked.append(url)
        raise ValueError("redirect requires separately approved robots policy")
    with pytest.raises(network.FetchError, match="separately approved"):
        network.fetch("https://public.example/start", redirect_policy=deny)
    assert checked == ["https://another-public.example/forbidden"]
    assert len(transport[0]) == 1 and transport[0][0].closed


def test_tls_failure_has_stage_and_closes_proxy_socket(transport, monkeypatch):
    class BrokenTLS:
        def wrap_socket(self, *args, **kwargs):
            raise TimeoutError("handshake timed out")

    monkeypatch.setattr(network.ssl, "create_default_context", lambda: BrokenTLS())
    with pytest.raises(Exception) as caught:
        network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert isinstance(caught.value, ValueError)
    assert caught.value.phase == "tls"
    assert transport[0][0].closed and transport[0][0].sock.closed


def test_no_proxy_hosts_use_pinned_direct_route(transport, monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:6850"})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: True)
    network.fetch("https://public.example/article")
    assert transport[1] == [("93.184.216.34", 443)]


def test_proxy_denial_does_not_retry_or_fall_back_to_direct(transport):
    transport[3][0].status = 403
    with pytest.raises(network.FetchError) as caught:
        network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert caught.value.phase == "response_headers"
    assert len(transport[0]) == 1 and not transport[1]
    assert transport[0][0].closed


@pytest.mark.parametrize("scenario", ["truncated", "oversized", "compressed"])
def test_proxy_keeps_response_integrity_limits(transport, scenario):
    response = transport[3][0]
    if scenario == "truncated":
        response.headers["Content-Length"] = "10"
    elif scenario == "compressed":
        response.headers["Content-Encoding"] = "br"
    else:
        response.headers["Content-Length"] = "5000001"
    with pytest.raises(network.FetchError):
        network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert transport[0][0].closed


def test_direct_connection_failure_exposes_stage(transport, monkeypatch):
    def broken_dial(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(network.socket, "create_connection", broken_dial)
    with pytest.raises(network.FetchError) as caught:
        network.fetch("https://public.example/article", proxy_url="")
    assert caught.value.phase == "tcp_connect"
    assert "timed out" in str(caught.value)


def test_redirect_proxy_policy_and_destination_are_rechecked(transport):
    transport[3][0].status = 302
    transport[3][0].headers["Location"] = "https://other.example/next"
    transport[3].append(Response())
    result = network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert result.url == "https://other.example/next"
    assert transport[2] == ["public.example", "other.example"]
    assert [c.requests[0][2]["Host"] for c in transport[0]] == ["public.example", "other.example"]
    assert all(c.closed for c in transport[0])


def test_identity_content_encoding_is_case_insensitive(transport):
    transport[3][0].headers["Content-Encoding"] = "Identity"
    assert network.fetch("https://public.example/article", proxy_url="").payload == b"article"


def test_gzip_response_is_decoded_within_both_byte_limits(transport):
    response = transport[3][0]
    encoded = gzip.compress(b"readable public article")
    response.payload = [encoded, b""]
    response.headers.update({"Content-Length": str(len(encoded)), "Content-Encoding": "gzip"})
    result = network.fetch("https://public.example/article", proxy_url="http://127.0.0.1:6850")
    assert result.payload == b"readable public article"
    assert transport[0][0].closed


@pytest.mark.parametrize("scenario", ["bomb", "truncated", "concatenated"])
def test_gzip_integrity_and_expansion_limit_remain_enforced(transport, scenario):
    response = transport[3][0]
    encoded = gzip.compress(b"a" * 5000 if scenario == "bomb" else b"article")
    if scenario == "truncated":
        encoded = encoded[:-5]
    elif scenario == "concatenated":
        encoded += gzip.compress(b"another article")
    response.payload = [encoded, b""]
    response.headers.update({"Content-Length": str(len(encoded)), "Content-Encoding": "gzip"})
    with pytest.raises(network.FetchError) as caught:
        network.fetch("https://public.example/article", max_bytes=200, proxy_url="")
    assert caught.value.phase == "response_decode"
    assert transport[0][0].closed
