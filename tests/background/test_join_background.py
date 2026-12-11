"""`tests/background/_join_background.py`: join background work, never poll for it.

Slow work is held on an event the test releases, so no outcome here depends on timing; only the
timeout cases wait out a bound, a short one.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor

import pytest

from tests.background._join_background import JoinError, join, join_async

SHORT_S = 0.05


@pytest.fixture
def release() -> Iterator[threading.Event]:
    """Holds the background work until the test (or its teardown) lets it go."""
    event = threading.Event()
    yield event
    event.set()


def _release_soon(release: threading.Event) -> None:
    threading.Timer(SHORT_S, release.set).start()


def test_a_thread_future_and_pool_are_joined(release: threading.Event) -> None:
    ran: list[str] = []

    def work(name: str) -> str:
        release.wait(10)
        ran.append(name)
        return name

    with ThreadPoolExecutor(max_workers=3) as pool:
        thread = threading.Thread(target=work, args=("thread",))
        thread.start()
        future = pool.submit(work, "future")
        pool.submit(work, "fire-and-forget")
        _release_soon(release)
        assert join(future) == "future"
        assert join([thread, pool]) is None
        assert sorted(ran) == ["fire-and-forget", "future", "thread"]


def test_a_collection_that_grows_while_joined_is_joined_whole() -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs: set[Future[None]] = set()
        ran: list[str] = []

        def first() -> None:
            jobs.add(pool.submit(ran.append, "follow-on"))

        jobs.add(pool.submit(first))
        join(jobs)
        assert ran == ["follow-on"]


def test_work_past_the_bound_fails_naming_it(release: threading.Event) -> None:
    thread = threading.Thread(target=release.wait, args=(10,), name="refresher")
    thread.start()
    with pytest.raises(JoinError, match="still running after 0.05s.*refresher"):
        join(thread, timeout=SHORT_S)
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(release.wait, 10)
        for job in (future, pool):
            with pytest.raises(JoinError, match="still running"):
                join(job, timeout=SHORT_S)
        release.set()
        join(pool)  # the abandoned drain left the pool usable


def test_the_exception_the_work_raised_comes_back() -> None:
    def boom() -> None:
        raise ValueError("the refresh failed")

    with ThreadPoolExecutor(max_workers=2) as pool:
        with pytest.raises(ValueError, match="the refresh failed"):
            join(pool.submit(boom))
        with pytest.raises(ValueError, match="the refresh failed"):
            join([pool.submit(str), pool.submit(boom)])


def test_a_live_task_set_is_joined_with_what_its_tasks_add() -> None:
    async def scenario() -> list[str]:
        tasks: set[asyncio.Task[None]] = set()
        ran: list[str] = []

        def start(name: str, then: str | None = None) -> None:
            async def work() -> None:
                await asyncio.sleep(0)
                ran.append(name)
                if then:
                    start(then)

            task = asyncio.create_task(work())
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        start("answer", then="follow-on")
        await join_async(tasks)
        assert await join_async(asyncio.create_task(asyncio.sleep(0, "value"))) == "value"
        return ran

    assert asyncio.run(scenario()) == ["answer", "follow-on"]


def test_a_task_past_the_bound_fails_and_is_left_running() -> None:
    async def scenario() -> None:
        task = asyncio.create_task(asyncio.Event().wait(), name="answer-job")
        with pytest.raises(JoinError, match="still running after 0.05s.*answer-job"):
            await join_async(task, timeout=SHORT_S)
        assert not task.done()
        task.cancel()

    asyncio.run(scenario())


def test_a_failed_or_cancelled_task_raises() -> None:
    async def boom() -> None:
        raise ValueError("the write failed")

    async def scenario() -> None:
        with pytest.raises(ValueError, match="the write failed"):
            await join_async([asyncio.create_task(boom())])
        cancelled = asyncio.create_task(asyncio.sleep(10))
        cancelled.cancel()
        with pytest.raises(JoinError, match="cancelled before it finished"):
            await join_async(cancelled)

    asyncio.run(scenario())


def test_a_task_of_another_loop_is_refused_at_once() -> None:
    other = asyncio.new_event_loop()
    task = other.create_task(asyncio.sleep(0))

    async def scenario() -> None:
        await join_async(task)

    try:
        with pytest.raises(JoinError, match="another event loop"):
            asyncio.run(scenario())
    finally:
        other.run_until_complete(task)
        other.close()


def test_the_wrong_kind_of_handle_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="join_async"):
        join(["not a handle"])

    async def scenario() -> None:
        await join_async([Future()])

    with pytest.raises(TypeError, match="go to join"):
        asyncio.run(scenario())
