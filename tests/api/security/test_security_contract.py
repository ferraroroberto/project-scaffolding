"""The vendored contract checks pass a safe implementation and fail an unsafe one.

The safe side is this scaffold's own `safe_outbound` and `webhook_replay`, plus a minimal
single-use ticket store; the unsafe side is the shape each check exists to catch.
"""

from __future__ import annotations

import secrets

import pytest

from src.safe_outbound import OutboundRefused, fetch
from src.webhook_replay import ReplayGuard
from tests.api.security._security_contract import (
    assert_redirect_to_metadata_refused,
    assert_replayed_delivery_refused,
    assert_ticket_single_use,
)


def test_the_redirect_check_passes_safe_outbound() -> None:
    assert_redirect_to_metadata_refused(lambda url: fetch(url, allow_loopback=True), refused=OutboundRefused)


def test_the_redirect_check_fails_a_fetch_that_returns_and_refuses_a_broad_error() -> None:
    with pytest.raises(pytest.fail.Exception):
        assert_redirect_to_metadata_refused(lambda url: None, refused=OutboundRefused)
    with pytest.raises(AssertionError, match="name the app's refusal error"):
        assert_redirect_to_metadata_refused(lambda url: None, refused=OSError)


def test_the_replay_check_passes_a_guard_and_fails_a_route_without_one() -> None:
    g = ReplayGuard(require_timestamp=False)
    assert_replayed_delivery_refused(lambda: g.check("delivery-1").ok)
    with pytest.raises(AssertionError, match="accepted twice"):
        assert_replayed_delivery_refused(lambda: True)


def test_the_ticket_check_passes_a_single_use_store_and_fails_a_reusable_one() -> None:
    live: set[str] = set()

    def mint() -> str:
        ticket = secrets.token_urlsafe(16)
        live.add(ticket)
        return ticket

    def redeem_once(ticket: str) -> bool:
        if ticket in live:
            live.discard(ticket)
            return True
        return False

    assert_ticket_single_use(mint, redeem_once)
    with pytest.raises(AssertionError, match="second connection"):
        assert_ticket_single_use(mint, lambda ticket: ticket in live)
