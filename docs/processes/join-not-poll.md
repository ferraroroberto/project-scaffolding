# Join, don't poll

**A test that starts background work joins it before asserting.** It waits on the work's own handle (the thread, the future, the pool, the task), never by sleeping and looking again, and never by hoping the work got there first.

A sleep is a guess about how long the work takes. The guess holds on the developer's machine and loses on a loaded one, so the test fails somewhere else, later, with a half-finished state (`running` where `done` was expected). Work that outlives its test is the same fault seen from the other side: it writes into the next test's state.

`tests/background/_join_background.py` is the helper (manifest key `join_background`; copy it with `/propagate-vendored join_background`). Stdlib only, Python 3.9.

## Example

```python
# bad: looks again until the job is done, and loses on a slow runner
for _ in range(100):
    if not client.get("/api/scan").json()["scanning"]:
        break
    time.sleep(0.05)

# fixed: join the app's own tasks on the client's loop, then read once
from tests.background._join_background import join_async

client.portal.call(join_async, scan_router.TASKS)
assert not client.get("/api/scan").json()["scanning"]
```

`client` is inside `with TestClient(app) as client:`, which holds one event loop for the whole test and exposes it as `client.portal`.

## What can be joined

| Call | Takes | Use |
|---|---|---|
| `join(job)` | a `threading.Thread`, a `concurrent.futures.Future`, a `ThreadPoolExecutor`, or a collection of them | from a plain test |
| `await join_async(job)` | an `asyncio` task or future, or a collection of them | on the loop that runs them |

- **A single future or task** returns its result.
- **A pool** means every call already submitted to it, including the fire-and-forget ones no one kept a future for. This is how a fixture clears a cache that an earlier test's refresh may still be writing: `join(POOL)`, then clear.
- **A live collection** (the set an app keeps its tasks in) is read again until nothing in it is left running, so follow-on work is joined too.
- **Failures come back.** The work's own exception is raised in the test, and so is a cancellation.
- **The wait is bounded** (`timeout=`, 30 s by default). Past it, `JoinError` (an `AssertionError`) names what was still running. Nothing is cancelled or killed.

## Limits

- **A thread's exception is not on its handle.** Python hands it to `threading.excepthook`, where pytest reports it as a warning, and `join()` returns normally. Submit the work to an executor and join the future when the test needs the error.
- **A task of another event loop cannot be joined.** A `TestClient` used without `with` runs each request on its own loop and cancels what the request left behind, so nothing is left to wait for. Hold one loop as above, or replace the app's "start it in the background" function so the test receives the work and runs it itself.
- **A pool is drained through its workers**, so a call that waits on a later submission to the same pool never frees them and ends in the timeout. Draining reports no result of the drained calls.
- **Another process has no handle here.** A server booting or a child writing a file is waited for by its own signal (a `Popen.wait`, a readiness probe). A probe loop that has nothing to join carries `# sleep-poll-exempt: <reason>`.

## The ratchet

The conventions ratchet's `sleep-poll` rule fails a new `time.sleep`, `asyncio.sleep` or `anyio.sleep` in a test module's wait loop: see [`sleep-poll`](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/conventions-ratchet.md).
