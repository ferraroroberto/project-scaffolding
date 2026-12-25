"""The slow-read snapshot: answered at once with its age, refreshed once behind the reply, unknown until read."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from types import SimpleNamespace

import pytest

from src.snapshots import read_snapshot
from src.snapshots.read_snapshot import CURRENT, STALE, UNKNOWN, ReadSnapshot


class _Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Source:
    """An upstream that counts its calls, can be held open and can fail."""

    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None
        self.gate: asyncio.Event | None = None

    async def __call__(self) -> dict[str, int]:
        self.calls += 1
        answer = {"n": self.calls}
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return answer


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    # The module's own name only: the event loop times its waits on the real time.monotonic.
    monkeypatch.setattr(read_snapshot, "time", SimpleNamespace(monotonic=fake))
    return fake


@pytest.fixture(autouse=True)
def _empty_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(read_snapshot, "_REGISTRY", {})
    yield


@pytest.fixture
def source() -> _Source:
    return _Source()


@pytest.fixture
def snap(source: _Source) -> ReadSnapshot[dict[str, int]]:
    return ReadSnapshot("t", source, max_age_s=60, stale_after_s=120, tick_s=5)


def run(scenario: Callable[[], Awaitable[None]]) -> None:
    async def bounded() -> None:
        await asyncio.wait_for(scenario(), timeout=10)

    asyncio.run(bounded())


async def settle() -> None:
    """Let the refresh behind a reply reach its end or its gate."""
    for _ in range(10):
        await asyncio.sleep(0)


def test_startup_fills_every_snapshot_so_the_first_reader_does_not_pay(clock: _Clock, source: _Source) -> None:
    other = _Source()
    first, second = ReadSnapshot("a", source, max_age_s=60), ReadSnapshot("b", other, max_age_s=60)

    async def scenario() -> None:
        await read_snapshot.run_all()
        assert (await first.read()).value == (await second.read()).value == {"n": 1}

    run(scenario)
    assert (source.calls, other.calls) == (1, 1)


def test_a_reader_during_the_first_fill_is_told_unknown_without_waiting(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    async def scenario() -> None:
        source.gate = asyncio.Event()
        fill = asyncio.create_task(read_snapshot.run_all())
        await settle()
        reading = await snap.read()
        assert reading.value is None
        assert reading.meta() == {"state": UNKNOWN, "age_seconds": None, "built_at": None, "error": None}
        source.gate.set()
        await fill
        await settle()
        assert (await snap.read()).state == CURRENT

    run(scenario)
    assert source.calls == 1


def test_a_read_that_returned_none_is_not_the_never_read_state(clock: _Clock) -> None:
    async def nothing() -> None:
        return None

    snap = ReadSnapshot("none", nothing, max_age_s=60)

    async def scenario() -> None:
        await snap.warm()
        reading = await snap.read()
        assert (reading.value, reading.state, reading.age_seconds) == (None, CURRENT, 0.0)

    run(scenario)


def test_an_old_value_is_served_at_once_with_its_age_and_refreshed_behind(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    async def scenario() -> None:
        await snap.warm()
        source.gate = asyncio.Event()
        clock.now += 61
        reading = await snap.read()
        assert (reading.value, reading.state, reading.age_seconds) == ({"n": 1}, CURRENT, 61.0)
        assert reading.built_at
        await settle()  # the refresh starts here, 61 s in
        clock.now += 60
        assert (await snap.read()).state == STALE  # still out, and now past stale_after_s
        source.gate.set()
        await settle()
        reading = await snap.read()
        assert (reading.value, reading.state) == ({"n": 2}, CURRENT)
        assert reading.age_seconds == 60.0  # counted from the start of the fetch

    run(scenario)


def test_readers_share_one_refresh(clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source) -> None:
    async def scenario() -> None:
        await snap.warm()
        clock.now += 61
        source.gate = asyncio.Event()
        await asyncio.gather(*(snap.read() for _ in range(5)))
        await settle()
        await asyncio.gather(*(snap.read() for _ in range(5)))
        source.gate.set()
        await settle()

    run(scenario)
    assert source.calls == 2


def test_a_dead_source_keeps_the_last_value_and_is_not_retried_per_request(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        await snap.warm()
        clock.now += 121
        source.error = RuntimeError("no route to 10.0.0.9")
        for _ in range(5):
            await snap.read()
            await settle()
        assert source.calls == 2
        reading = await snap.read()
        assert (reading.value, reading.state, reading.error) == ({"n": 1}, STALE, "RuntimeError")
        clock.now += 5
        source.error = None
        await snap.read()
        await settle()
        reading = await snap.read()
        assert (reading.state, reading.error) == (CURRENT, None)

    with caplog.at_level(logging.WARNING, logger="read_snapshot"):
        run(scenario)
    assert "no route to 10.0.0.9" in caplog.text


def test_a_failed_startup_fill_stays_unknown_with_its_error_until_a_read_retries(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    async def scenario() -> None:
        source.error = OSError("gone")
        await read_snapshot.run_all()
        reading = await snap.read()
        assert (reading.value, reading.state, reading.error) == (None, UNKNOWN, "OSError")
        source.error = None
        clock.now += 5
        await snap.read()
        await settle()
        assert (await snap.read()).state == CURRENT

    run(scenario)


def test_after_a_mark_the_next_read_waits_for_the_refetch(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    async def scenario() -> None:
        await snap.warm()
        read_snapshot.invalidate("t", "not-registered")
        assert (await snap.read()).value == {"n": 2}
        source.error = RuntimeError("down")
        snap.invalidate()
        reading = await snap.read()
        assert (reading.value, reading.state, reading.error) == ({"n": 2}, STALE, "RuntimeError")
        await snap.read()  # not retried inside tick_s

    run(scenario)
    assert source.calls == 3


@pytest.mark.parametrize("write", ["update", "invalidate"])
def test_a_write_survives_a_fetch_already_in_flight(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source, write: str
) -> None:
    async def scenario() -> None:
        await snap.warm()
        clock.now += 61
        source.gate = asyncio.Event()
        await snap.read()
        await settle()  # the refresh is out, carrying data from before the write
        if write == "update":
            snap.update(lambda value: {**value, "n": 99})
            assert (await snap.read()).value == {"n": 99}
        else:
            snap.invalidate()
        source.gate.set()
        await settle()
        assert (await snap.read()).value == ({"n": 99} if write == "update" else {"n": 3})

    run(scenario)


def test_callers_that_act_on_the_value_wait_for_one_fresh_enough(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    async def scenario() -> None:
        assert await snap.read_fresh() == {"n": 1}
        assert await snap.read_fresh() == {"n": 1}
        clock.now += 61
        assert await snap.read_fresh() == {"n": 2}
        assert await snap.read_since(clock.now) == {"n": 2}
        assert await snap.read_since(clock.now + 1) == {"n": 3}
        source.error = RuntimeError("down")
        with pytest.raises(RuntimeError):
            await snap.refresh()

    run(scenario)


def test_the_tick_runs_only_while_someone_reads(clock: _Clock, source: _Source) -> None:
    snap = ReadSnapshot("ticked", source, max_age_s=60, tick_s=30, demand_window_s=60)

    async def scenario() -> None:
        await snap.warm()
        clock.now += 30
        await snap.tick_once()
        assert source.calls == 1  # filled, never read
        await snap.read()
        await snap.tick_once()
        await snap.tick_once()
        assert source.calls == 2  # the second tick found a value just fetched
        clock.now += 61
        await snap.tick_once()
        assert source.calls == 2

    run(scenario)


def test_a_snapshot_outlives_the_loop_its_refresh_was_left_on(
    clock: _Clock, snap: ReadSnapshot[dict[str, int]], source: _Source
) -> None:
    """A test client runs one loop per app over the same module-level snapshot."""

    async def leaves_a_refresh_out() -> None:
        source.gate = asyncio.Event()
        await snap.read()
        await settle()

    async def next_app() -> None:
        source.gate = None
        await snap.read()
        await settle()
        assert (await snap.read()).state == CURRENT

    run(leaves_a_refresh_out)
    clock.now += 5
    run(next_app)
