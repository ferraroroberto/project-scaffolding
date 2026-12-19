"""`src/webhook_replay.py`: one acceptance per delivery id, a freshness window, a bounded store; a fake clock."""

from __future__ import annotations

import threading

import pytest

from src.webhook_replay import (
    ACCEPTED,
    FROM_FUTURE,
    NO_ID,
    NO_TIMESTAMP,
    REPLAYED,
    STALE,
    STORE_FULL,
    ReplayGuard,
)


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def guard(clock: Clock, **kw: object) -> ReplayGuard:
    return ReplayGuard(window_s=300, clock=clock, **kw)  # type: ignore[arg-type]


def test_a_delivery_is_accepted_once_and_a_repeat_is_replayed() -> None:
    clock = Clock()
    g = guard(clock)
    assert g.check("d-1", clock.now).reason == ACCEPTED
    clock.now += 10
    v = g.check("d-1", clock.now - 10)
    assert (v.ok, v.reason) == (False, REPLAYED)
    assert g.check("d-2", clock.now).ok


@pytest.mark.parametrize(("delivery_id", "offset", "reason"), [
    ("d", -301.0, STALE),
    ("d", 301.0, FROM_FUTURE),
    ("", 0.0, NO_ID),
    (None, 0.0, NO_ID),
    ("x" * 201, 0.0, NO_ID),
])
def test_each_refusal_has_its_own_reason(delivery_id: str | None, offset: float, reason: str) -> None:
    clock = Clock()
    v = guard(clock).check(delivery_id, clock.now + offset)
    assert (v.ok, v.reason) == (False, reason)


def test_a_timestamp_is_required_unless_the_guard_says_otherwise() -> None:
    clock = Clock()
    assert guard(clock).check("d").reason == NO_TIMESTAMP
    g = guard(clock, require_timestamp=False)
    assert g.check("d").reason == ACCEPTED and g.check("d").reason == REPLAYED


def test_a_full_store_refuses_rather_than_forgets_and_frees_up_as_ids_age_out() -> None:
    clock = Clock()
    g = guard(clock, max_ids=2)
    assert g.check("a", clock.now).ok and g.check("b", clock.now).ok
    assert g.check("c", clock.now).reason == STORE_FULL
    assert g.check("a", clock.now).reason == REPLAYED  # nothing was forgotten to make room
    clock.now += 301
    assert g.check("c", clock.now).ok


def test_concurrent_copies_of_one_delivery_are_accepted_once() -> None:
    clock = Clock()
    g = guard(clock)
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def send() -> None:
        barrier.wait()
        results.append(g.check("same", clock.now).ok)

    threads = [threading.Thread(target=send) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert sorted(results) == [False] * 7 + [True]


def test_a_bad_configuration_is_refused() -> None:
    with pytest.raises(ValueError):
        ReplayGuard(window_s=0)
    with pytest.raises(ValueError):
        ReplayGuard(max_ids=0)
