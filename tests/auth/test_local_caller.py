"""`src/local_caller.py`: only a direct loopback request is this PC.

A local reverse proxy or tunnel connects from loopback too, so a loopback peer
that carries a forwarding header is the proxy's hop and counts as remote. The
check runs end to end through a real Starlette request, so header lookup is the
same case-insensitive map an app sees.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from src.local_caller import PROXY_HEADERS, is_local_caller, is_loopback


@pytest.mark.parametrize(
    ("peer", "headers", "local"),
    [
        # direct loopback
        ("127.0.0.1", {}, True),
        ("127.0.0.5", {}, True),
        ("::1", {}, True),
        ("::ffff:127.0.0.1", {}, True),
        # proxied loopback: the peer is the proxy, not the caller
        ("127.0.0.1", {"x-forwarded-for": "127.0.0.1"}, False),
        ("127.0.0.1", {"forwarded": "for=203.0.113.9"}, False),
        ("127.0.0.1", {"tailscale-funnel-request": "?1"}, False),
        ("127.0.0.1", {"cf-connecting-ip": "203.0.113.9"}, False),
        ("::1", {"x-real-ip": ""}, False),
        # remote, or no peer address at all
        ("192.168.1.5", {}, False),
        ("100.64.0.7", {}, False),
        ("localhost", {}, False),
        ("testclient", {}, False),
        ("", {}, False),
        (None, {}, False),
    ],
)
def test_is_local_caller(peer: str | None, headers: dict[str, str], local: bool) -> None:
    assert is_local_caller(peer, headers) is local


@pytest.mark.parametrize("name", PROXY_HEADERS)
def test_every_proxy_header_makes_a_loopback_request_remote(name: str) -> None:
    assert is_local_caller("127.0.0.1", {name: "x"}) is False


def test_headers_are_matched_whatever_their_case_on_a_real_request() -> None:
    app = FastAPI()

    @app.get("/who")
    def who(request: Request) -> dict[str, bool]:
        return {"local": is_local_caller("127.0.0.1", request.headers)}

    client = TestClient(app)
    assert client.get("/who").json() == {"local": True}
    assert client.get("/who", headers={"X-Forwarded-For": "203.0.113.9"}).json() == {"local": False}
    assert client.get("/who", headers={"Tailscale-Funnel-Request": "?1"}).json() == {"local": False}


@pytest.mark.parametrize(
    ("host", "loopback"),
    [("127.0.0.1", True), ("::1", True), ("::ffff:127.0.0.1", True), ("localhost", True), ("LOCALHOST", True),
     ("192.168.1.20", False), ("fe80::1%12", False), ("", False), (None, False), ("evil", False)],
)
def test_is_loopback(host: str | None, loopback: bool) -> None:
    assert is_loopback(host) is loopback
