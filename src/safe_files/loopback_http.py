"""HTTP calls to this machine's own listeners that ignore the environment's proxy and CA settings.

`HTTP_PROXY`, `HTTPS_PROXY`, `REQUESTS_CA_BUNDLE` and their kin describe how to reach the outside world. A
call to `127.0.0.1`, `::1` or `localhost` that honours them is sent to a proxy that cannot see a local
listener, or fails on a bundle that holds no local certificate, and a healthy app reads as dead. A session
with `trust_env=False` reads neither, so this module keeps one for loopback and refuses any other host.

Vendor-verbatim: copy this file byte-identical into `src/` (manifest key `loopback_http`, which needs
`pooled_http`) or take it from the `fleet-helpers` package. The conventions ratchet's `loopback-env` rule
points here.
"""

from __future__ import annotations

import ipaddress
import urllib.request
from typing import Any
from urllib.parse import urlsplit

import requests

from src.pooled_http import build_session, pooled_request


def is_loopback_url(url: str) -> bool:
    """Is the host of `url` `localhost` or a loopback address (`127.0.0.0/8`, `::1`)?"""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def loopback_session(pool_size: int = 20) -> requests.Session:
    """A pooled `requests.Session` that reads no proxy, CA bundle or `.netrc` from the environment."""
    session = build_session(pool_size)
    session.trust_env = False
    return session


#: One per process, like `pooled_http.SESSION`; a caller needing a different pool size builds its own.
LOOPBACK_SESSION = loopback_session()


def loopback_request(method: str, url: str, *, timeout: float, **kwargs: Any) -> requests.Response:
    """`pooled_request` over the environment-free session; a url that is not loopback raises `ValueError`.

    The refusal is the point: a helper that quietly sent a public url past the user's proxy would be a
    worse bug than the one it fixes.
    """
    if not is_loopback_url(url):
        raise ValueError(f"loopback_request: not a loopback url: {url!r}")
    kwargs.setdefault("session", LOOPBACK_SESSION)
    # security-exempt: the url was checked loopback just above, so it can only name a listener on this machine
    return pooled_request(method, url, timeout=timeout, **kwargs)


def loopback_opener(*handlers: Any) -> urllib.request.OpenerDirector:
    """A `urllib` opener with no proxy handler, for a caller that has no `requests`; `handlers` are added as given.

    `urllib.request.urlopen` builds its proxy handler from the environment; this opener's is empty.
    """
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), *handlers)
