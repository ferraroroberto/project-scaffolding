"""A slow read answered from memory: the last value with its age, refreshed behind the reply.

The rule it implements (docs/webapp/slow-reads.md): a read that can take over 250 ms (hardware, git,
SSH, a CLI, a cloud login) never sits inside a request. :meth:`ReadSnapshot.read` answers at once with
the last value and how old it is, and leaves one shared refresh running behind the reply.

**States.** Every answer is a :class:`Reading` that says which of three it is:

- ``unknown``: nothing has been read yet. ``value`` is ``None`` and must not be shown as an empty success.
- ``current``: the value is within ``stale_after_s``.
- ``stale``: older than that, or a write has replaced it and the refetch failed. ``error`` names the last
  failed refresh, so "last good reading, source not answering" is its own state.

Age counts from the moment the fetch *started*, so it is the age of the oldest data in the value. A fetch
that fails must raise; one that returns an empty value has read an empty value.

**Startup.** ``run_all()``, started from the app's lifespan, fills every snapshot once and then runs the
ticks. A reader that arrives before the fill ends gets ``unknown``, not a wait.

**Ticks.** With ``demand_window_s`` set, the snapshot also refetches every ``tick_s`` while it was read
within that window, and idles otherwise, so an unwatched app polls nothing upstream. The default has no
tick: the source sees a refresh only behind a read.

**Callers that act on the value.** A loop that must not act on an old reading waits for one instead:
:meth:`ReadSnapshot.read_fresh` (no older than ``max_age_s``), :meth:`ReadSnapshot.read_since` (fetched
after a moment the caller names) or :meth:`ReadSnapshot.refresh` (fetched now). They share their result
with every reader, and their errors propagate.

**Writes.** A write in this process applies its read-back (:meth:`ReadSnapshot.update`) or marks the
value wrong (:meth:`ReadSnapshot.invalidate`). After a mark the next ``read`` waits for the refetch: the
held value is known to be wrong, not just old, and showing it would undo the write on screen. A fetch
already in flight when a write lands carries data from before it, so patches are applied again on top of
its result and a mark survives it.

Everything runs on one event loop, so the state needs no thread lock; blocking code goes through the
app's own named pool inside ``fetch``.

Wiring::

    MODELS = ReadSnapshot("models", lambda: run_on(OUTBOUND, list_models), max_age_s=600)
    fills = asyncio.create_task(read_snapshot.run_all())   # in the lifespan; cancel it on shutdown

    reading = await MODELS.read()
    return {"models": reading.value, "models_reading": reading.meta()}

Part of the fleet-helpers package (manifest key ``read_snapshot``), stdlib only, Python 3.9+.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Generic, TypeVar

UNKNOWN = "unknown"
CURRENT = "current"
STALE = "stale"

logger = logging.getLogger("read_snapshot")

T = TypeVar("T")

_REGISTRY: dict[str, ReadSnapshot[Any]] = {}


def registered() -> list[ReadSnapshot[Any]]:
    """Every snapshot constructed so far."""
    return list(_REGISTRY.values())


async def run_all() -> None:
    """Fill every registered snapshot at once, then run the ticks of those that have one."""
    await asyncio.gather(*(snap.run() for snap in registered()))


def invalidate(*names: str) -> None:
    """Mark each named snapshot wrong, for a writer that does not import its owner; an unregistered name is skipped."""
    for name in names:
        snap = _REGISTRY.get(name)
        if snap is not None:
            snap.invalidate()


@dataclass(frozen=True)
class Reading(Generic[T]):  # noqa: UP046 -- type parameters need 3.12, some adopters run 3.9
    """What a read answers with: the value, and what is known about it."""

    value: T | None
    state: str
    age_seconds: float | None
    built_at: str | None
    error: str | None

    def meta(self) -> dict[str, Any]:
        """The fields a reply carries beside the value, so the page can show "updated N s ago"."""
        return {"state": self.state, "age_seconds": self.age_seconds, "built_at": self.built_at, "error": self.error}


class ReadSnapshot(Generic[T]):  # noqa: UP046 -- as above
    """One slow read held in memory, with single-flight refreshes."""

    def __init__(
        self,
        name: str,
        fetch: Callable[[], Awaitable[T]],
        *,
        max_age_s: float,
        stale_after_s: float | None = None,
        tick_s: float = 30.0,
        demand_window_s: float = 0.0,
    ) -> None:
        """``max_age_s``: a read past it starts a refresh. ``stale_after_s``: past it the answer says
        ``stale`` (default: ``max_age_s``). ``tick_s``: the tick, and the least time between the end of one
        refresh and the next one a read starts, so a failing source is not retried on every request."""
        self.name = name
        self._fetch = fetch
        self.max_age_s = max_age_s
        self.stale_after_s = max_age_s if stale_after_s is None else stale_after_s
        self.tick_s = tick_s
        self.demand_window_s = demand_window_s
        self.reset()
        _REGISTRY[name] = self

    def reset(self) -> None:
        """Drop all state (construction, and tests)."""
        self._has_value = False
        self._value: T | None = None
        self._built = float("-inf")  # monotonic, at the start of the fetch that gave the value
        self._built_at: str | None = None
        self._attempted = float("-inf")  # monotonic, at the end of the last fetch, ok or not
        self._error: str | None = None
        self._dirty = False
        self._in_flight = False
        self._patches_in_flight: list[Callable[[T], T]] = []
        self._marked_in_flight = False
        self._last_demand = float("-inf")
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self._background: asyncio.Task[None] | None = None

    def _guard(self) -> asyncio.Lock:
        """The lock of the running loop. A module-level snapshot outlives a loop (a test client starts one per
        app), and a lock or task left on a closed loop would block every later refresh."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._loop, self._lock, self._background = loop, asyncio.Lock(), None
        return self._lock

    def _needs_fetch(self) -> bool:
        return not self._has_value or self._dirty or time.monotonic() - self._built > self.max_age_s

    def _may_retry(self) -> bool:
        return time.monotonic() - self._attempted >= self.tick_s

    async def read(self) -> Reading[T]:
        """The last value and its age, at once; a refresh runs behind the reply when it is due.

        Waits only after :meth:`invalidate`, when the held value is known to be wrong. Never raises for a
        failed fetch: the answer's ``state`` and ``error`` say so.
        """
        lock = self._guard()
        self._last_demand = time.monotonic()
        if self._has_value and self._dirty:
            async with lock:
                if self._dirty and (self._error is None or self._may_retry()):
                    await self._try_refresh("after a write")
        elif self._needs_fetch() and self._may_retry():
            self._refresh_behind(lock)
        return self.peek()

    def peek(self) -> Reading[T]:
        """The same answer without starting anything, for a caller off the event loop."""
        if not self._has_value:
            return Reading(None, UNKNOWN, None, None, self._error)
        age = max(0.0, time.monotonic() - self._built)
        state = STALE if self._dirty or age > self.stale_after_s else CURRENT
        return Reading(self._value, state, round(age, 1), self._built_at, self._error)

    def _refresh_behind(self, lock: asyncio.Lock) -> None:
        if self._background is not None and not self._background.done():
            return

        async def refresh_once() -> None:
            async with lock:
                if self._needs_fetch():  # whoever held the lock may have just fetched
                    await self._try_refresh("behind a read")

        self._background = asyncio.get_running_loop().create_task(refresh_once())

    async def refresh(self, fetch: Callable[[], Awaitable[T]] | None = None) -> T:
        """Fetch now (with ``fetch``, else the snapshot's own) and share the result. Errors propagate."""
        async with self._guard():
            return await self._refresh(fetch)

    async def read_fresh(self, fetch: Callable[[], Awaitable[T]] | None = None) -> T:
        """A value no older than ``max_age_s``, waiting for a fetch when there is none. Errors propagate."""
        if self._needs_fetch():
            async with self._guard():
                if self._needs_fetch():
                    return await self._refresh(fetch)
        return self._value  # type: ignore[return-value]  # held, or _needs_fetch() was true

    async def read_since(self, since: float, fetch: Callable[[], Awaitable[T]] | None = None) -> T:
        """The value of a fetch that started at or after ``since`` (``time.monotonic()``). Errors propagate."""
        async with self._guard():
            if not self._has_value or self._dirty or self._built < since:
                return await self._refresh(fetch)
            return self._value  # type: ignore[return-value]  # held: checked above

    async def _refresh(self, fetch: Callable[[], Awaitable[T]] | None = None) -> T:
        """Fetch, install and return the value. The caller holds the lock."""
        started, built_at = time.monotonic(), datetime.now().astimezone().isoformat(timespec="seconds")
        self._in_flight, self._patches_in_flight, self._marked_in_flight = True, [], False
        try:
            value = await (fetch or self._fetch)()
        except Exception as exc:
            # The type only: a reply carries it, and a message can hold a path, a host or a credential.
            self._error = type(exc).__name__
            raise
        finally:
            self._in_flight = False
            self._attempted = time.monotonic()
        for patch in self._patches_in_flight:
            value = patch(value)
        self._value, self._has_value, self._built, self._built_at = value, True, started, built_at
        self._dirty, self._error = self._marked_in_flight, None
        return value

    async def _try_refresh(self, reason: str) -> None:
        try:
            await self._refresh()
        except Exception as exc:  # noqa: BLE001 -- recorded in the reading's state and error; a reader never sees it raised
            kept = "still serving the last value" if self._has_value else "still unknown"
            logger.warning("⚠️ %s: refresh %s failed, %s: %s", self.name, reason, kept, exc)

    def update(self, patch: Callable[[T], T]) -> None:
        """Apply a write's read-back now, and on top of any fetch still in flight."""
        if self._in_flight:
            self._patches_in_flight.append(patch)
        if self._has_value:
            self._value = patch(self._value)  # type: ignore[arg-type]  # held: checked above

    def invalidate(self) -> None:
        """A write whose result is not at hand: the next read waits for a refetch."""
        self._dirty = True
        self._marked_in_flight = True

    async def warm(self) -> None:
        """Fill once at startup. A failure is logged and leaves the state ``unknown`` for a read to retry."""
        async with self._guard():
            if not self._has_value:
                await self._try_refresh("at startup")

    async def tick_once(self) -> None:
        """Refetch if someone read within the demand window and nobody fetched since the last tick."""
        if time.monotonic() - self._last_demand > self.demand_window_s:
            return
        async with self._guard():
            if self._dirty or time.monotonic() - self._built >= self.tick_s / 2:
                await self._try_refresh("on a tick")

    async def run(self) -> None:
        """Fill, then tick while there is a demand window; returns after the fill when there is none."""
        await self.warm()
        # request-budget-exempt: a pass with no reader in demand_window_s does nothing; the owner sets tick_s
        while self.demand_window_s > 0:
            await asyncio.sleep(self.tick_s)
            await self.tick_once()
