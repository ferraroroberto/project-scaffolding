"""`src/safe_outbound.py`: address checks, URL checks, redirect re-checks, pinning, caps.

Name resolution is a fake resolver, so no test depends on DNS. The redirect, pinning and cap tests
talk to a real HTTP server on loopback, with `allow_loopback=True` for that first hop only.
"""

from __future__ import annotations

import http.server
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

from src.safe_outbound import OutboundRefused, address_refusal, check_url, fetch


def resolver(table: dict[str, list[str]], calls: list[str] | None = None) -> Callable[[str, int], list[str]]:
    def resolve(host: str, port: int) -> list[str]:
        if calls is not None:
            calls.append(host)
        if host not in table:
            raise OutboundRefused("resolve_failed", host)
        return table[host]
    return resolve


@pytest.mark.parametrize(("address", "allow_loopback", "reason"), [
    ("93.184.215.14", False, None),
    ("2606:4700:4700::1111", False, None),
    ("10.1.2.3", False, "private_address"),
    ("192.168.1.10", False, "private_address"),
    ("100.64.0.7", False, "private_address"),  # shared address space (CGNAT, tailnets)
    ("0.0.0.0", False, "private_address"),
    ("224.0.0.1", False, "private_address"),
    ("fe80::1%3", False, "private_address"),
    ("::ffff:10.0.0.1", False, "private_address"),  # IPv4 mapped into IPv6
    ("169.254.169.254", False, "metadata_address"),
    ("fd00:ec2::254", False, "metadata_address"),
    ("127.0.0.1", False, "loopback_address"),
    ("::1", False, "loopback_address"),
    ("::ffff:127.0.0.1", False, "loopback_address"),
    ("127.0.0.1", True, None),
    ("10.1.2.3", True, "private_address"),  # the loopback allowance never opens the LAN
    ("169.254.169.254", True, "metadata_address"),
    ("not-an-address", False, "bad_address"),
])
def test_each_address_class_has_its_verdict(address: str, allow_loopback: bool, reason: str | None) -> None:
    assert address_refusal(address, allow_loopback=allow_loopback) == reason


@pytest.mark.parametrize(("url", "reason"), [
    ("file:///etc/passwd", "bad_scheme"),
    ("gopher://public.test/", "bad_scheme"),
    ("https://user:pw@public.test/", "credentials_in_url"),
    ("http:///nohost", "no_host"),
    ("https://public.test:99999/", "bad_port"),
    ("https://unknown.test/", "resolve_failed"),
    ("https://mixed.test/", "private_address"),  # one public and one internal record: refused
    ("https://empty.test/", "resolve_failed"),
])
def test_a_url_is_refused_with_its_own_reason(url: str, reason: str) -> None:
    table = {"public.test": ["93.184.215.14"], "mixed.test": ["93.184.215.14", "10.0.0.5"], "empty.test": []}
    with pytest.raises(OutboundRefused) as caught:
        check_url(url, resolver=resolver(table))
    assert caught.value.reason == reason


def test_a_public_url_resolves_to_a_pinned_target() -> None:
    target = check_url("https://public.test/a?b=1", resolver=resolver({"public.test": ["93.184.215.14"]}))
    assert (target.scheme, target.host, target.port, target.path, target.address) == (
        "https", "public.test", 443, "/a?b=1", "93.184.215.14")


# ------------------------------------------------------------------- live hops

Route = Callable[[http.server.BaseHTTPRequestHandler], None]


@contextmanager
def server(routes: dict[str, Route], seen: list[dict[str, str]]) -> Iterator[int]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def _serve(self) -> None:
            # Unread body bytes make Windows reset the connection on close, ahead of the response.
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append({"method": self.command, "path": self.path, "body": body.decode(),
                         **{k.lower(): v for k, v in self.headers.items()}})
            routes[self.path](self)

        do_GET = do_POST = _serve  # noqa: N815 - the stdlib handler's method names

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the stdlib signature
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def redirect(location: str, status: int = 302) -> Route:
    def answer(h: http.server.BaseHTTPRequestHandler) -> None:
        h.send_response(status)
        h.send_header("Location", location)
        h.send_header("Content-Length", "0")
        h.end_headers()
    return answer


def ok(body: bytes = b"done") -> Route:
    def answer(h: http.server.BaseHTTPRequestHandler) -> None:
        h.send_response(200)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)
    return answer


@pytest.mark.parametrize(("location", "reason"), [
    ("http://169.254.169.254/latest/meta-data/", "metadata_address"),
    ("http://internal.test/admin", "private_address"),
    ("ftp://public.test/", "bad_scheme"),
])
def test_every_redirect_hop_is_rechecked(location: str, reason: str) -> None:
    seen: list[dict[str, str]] = []
    table = {"internal.test": ["10.9.8.7"], "public.test": ["93.184.215.14"]}
    with server({"/go": redirect(location)}, seen) as port:
        with pytest.raises(OutboundRefused) as caught:
            fetch(f"http://127.0.0.1:{port}/go", allow_loopback=True, resolver=resolver(table))
    assert caught.value.reason == reason
    assert [s["path"] for s in seen] == ["/go"]


def test_redirects_are_capped() -> None:
    seen: list[dict[str, str]] = []
    with server({"/loop": redirect("/loop")}, seen) as port:
        with pytest.raises(OutboundRefused) as caught:
            fetch(f"http://127.0.0.1:{port}/loop", allow_loopback=True, max_redirects=2)
    assert caught.value.reason == "too_many_redirects" and len(seen) == 3


def test_the_connection_goes_to_the_checked_address_under_the_host_name() -> None:
    seen: list[dict[str, str]] = []
    calls: list[str] = []
    with server({"/a": redirect("/b"), "/b": ok()}, seen) as port:
        resp = fetch(f"http://app.test:{port}/a", allow_loopback=True,
                     resolver=resolver({"app.test": ["127.0.0.1"]}, calls))
    assert resp.status == 200 and resp.body == b"done"
    assert [s["host"] for s in seen] == [f"app.test:{port}"] * 2
    assert calls == ["app.test", "app.test"]  # one lookup per hop: the connect never resolves again
    assert resp.redirects == [f"http://app.test:{port}/a"] and resp.url == f"http://app.test:{port}/b"


def test_credentials_stay_with_their_origin_and_a_303_becomes_a_get() -> None:
    first: list[dict[str, str]] = []
    second: list[dict[str, str]] = []
    with server({"/land": ok()}, second) as other:
        with server({"/post": redirect(f"http://127.0.0.1:{other}/land", 303)}, first) as port:
            fetch(f"http://127.0.0.1:{port}/post", method="POST", body=b"{}", allow_loopback=True,
                  headers={"Authorization": "Bearer x", "Content-Type": "application/json", "X-Trace": "1"})
    assert first[0]["authorization"] == "Bearer x" and first[0]["method"] == "POST"
    assert first[0]["body"] == "{}"  # the fixture consumed the request before answering it
    assert second[0]["method"] == "GET" and "authorization" not in second[0] and "content-type" not in second[0]
    assert second[0]["x-trace"] == "1"


def test_a_body_over_the_cap_is_refused() -> None:
    with server({"/big": ok(b"x" * 64)}, []) as port:
        with pytest.raises(OutboundRefused) as caught:
            fetch(f"http://127.0.0.1:{port}/big", allow_loopback=True, max_body=10)
    assert caught.value.reason == "body_too_large"


def test_loopback_is_refused_unless_the_call_allows_it() -> None:
    with server({"/x": ok()}, []) as port:
        with pytest.raises(OutboundRefused) as caught:
            fetch(f"http://127.0.0.1:{port}/x")
    assert caught.value.reason == "loopback_address"
