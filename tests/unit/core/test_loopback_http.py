"""`src.safe_files.loopback_http`: a call to this machine ignores the environment's proxy and CA settings."""

from __future__ import annotations

import http.server
import threading
from collections.abc import Iterator

import pytest
import requests

from src.safe_files import loopback_http as lh

PROXY_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


class _Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 -- the stdlib's handler name
        body = b"hello"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        """Keep the test output clean."""


@pytest.fixture()
def app_url() -> Iterator[str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Hello)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture()
def dead_proxy(monkeypatch: pytest.MonkeyPatch) -> str:
    """Every proxy variable names a port nothing listens on, and no `NO_PROXY` rescues loopback."""
    proxy = "http://127.0.0.1:9"
    for name in PROXY_ENV:
        monkeypatch.setenv(name, proxy)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("urllib.request.getproxies", lambda: {"http": proxy, "https": proxy})
    return proxy


def test_a_set_proxy_is_ignored_for_loopback(app_url: str, dead_proxy: str) -> None:
    assert lh.loopback_request("GET", app_url, timeout=5).text == "hello"


def test_the_same_call_through_a_plain_session_goes_to_the_proxy(app_url: str, dead_proxy: str) -> None:
    # The control: without it a green test above could mean the proxy was never read at all.
    with pytest.raises(requests.exceptions.RequestException):
        requests.Session().get(app_url, timeout=5)


def test_https_proxy_and_ca_bundle_are_not_read_for_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "does-not-exist.pem")
    monkeypatch.setenv("CURL_CA_BUNDLE", "does-not-exist.pem")
    url = "https://127.0.0.1:1/"
    plain = requests.Session().merge_environment_settings(url, {}, None, None, None)
    assert plain["proxies"].get("https") == "http://127.0.0.1:9"
    assert plain["verify"] == "does-not-exist.pem"
    assert lh.LOOPBACK_SESSION.trust_env is False
    safe = lh.LOOPBACK_SESSION.merge_environment_settings(url, {}, None, None, None)
    assert safe["proxies"] == {}
    assert safe["verify"] is True


def test_a_session_from_the_builder_ignores_the_environment_too() -> None:
    assert lh.loopback_session().trust_env is False


@pytest.mark.parametrize("url", ["https://example.com/", "http://192.168.1.5:8000/", "http://127.0.0.1.evil.test/"])
def test_a_url_that_is_not_loopback_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="not a loopback url"):
        lh.loopback_request("GET", url, timeout=1)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://127.0.0.1:8000/x", True),
        ("https://127.1.2.3/", True),
        ("http://[::1]:9/", True),
        ("http://localhost/", True),
        ("http://LOCALHOST:80/", True),
        ("http://example.com/", False),
        ("http://127.0.0.1.evil.test/", False),
        ("/relative", False),
        ("", False),
    ],
)
def test_is_loopback_url(url: str, expected: bool) -> None:
    assert lh.is_loopback_url(url) is expected


def test_the_urllib_opener_reaches_a_local_app_past_a_dead_proxy(app_url: str, dead_proxy: str) -> None:
    with lh.loopback_opener().open(app_url, timeout=5) as resp:
        assert resp.read() == b"hello"
