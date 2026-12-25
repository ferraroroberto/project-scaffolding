# Slow reads

A read that can take over 250 ms never sits inside a request. It answers with its last value and that value's age, refreshes behind the reply, and is filled when the app starts. This page is the rule and the shared helper that implements it; how often a page asks is the [polling budget](polling-budget.md).

## Why

A cache with a fixed expiry makes the next reader wait for the rebuild. Fleet apps restart several times a day, so the empty cache after a start is a daily cost too: hardware, git, SSH and CLI reads made that one reader wait from 1.5 s to 14 s.

## The rule

1. **Answer at once** with the last value and its age, however old it is.
2. **Refresh behind the reply**, one refresh at a time however many readers ask.
3. **Fill at startup**, from the app's lifespan, without holding up the start.
4. **Never read is `unknown`**, never an empty success. A failed refresh keeps the last value and names the failure.
5. **Send the age to the page**, so it can show "updated N s ago".

A read that acts on the value (an automation loop, a safety check) is not a page read: it waits for a value as fresh as it needs.

## The helper

`src/snapshots/read_snapshot.py` ships in the [`fleet-helpers` package](../shared-code/helpers-package.md) from 1.3.0 (manifest key `read_snapshot`). It is asyncio, standard library only.

```python
from src.snapshots import read_snapshot
from src.snapshots.read_snapshot import ReadSnapshot

MODELS = ReadSnapshot("models", lambda: run_on(OUTBOUND, list_models), max_age_s=600)

# In the lifespan; cancel it on shutdown.
fills = asyncio.create_task(read_snapshot.run_all())

@router.get("/api/models")
async def models() -> dict[str, Any]:
    reading = await MODELS.read()
    return {"models": reading.value, "models_reading": reading.meta()}
```

`reading.meta()` is what the page needs beside the value:

| Field | Meaning |
|---|---|
| `state` | `unknown` (never read), `current`, or `stale` (past `stale_after_s`, or replaced by a write whose refetch failed) |
| `age_seconds` | Seconds since the fetch that gave the value started; `null` while unknown |
| `built_at` | The same moment as local time |
| `error` | The type of the last failed refresh, `null` after a success. The message goes to the `read_snapshot` log only, since it can hold a path or a host |

What each caller uses:

| Caller | Call |
|---|---|
| A page's read | `read()`: never waits, never raises. The one exception: after `invalidate()` it waits for the refetch, because the held value is known to be wrong |
| A loop that acts on the value | `read_fresh()` (no older than `max_age_s`), `read_since(moment)` or `refresh()`: they wait, and errors propagate |
| A write | `update(patch)` with its read-back, else `invalidate()`. Both survive a fetch already in flight |

Settings of a snapshot:

- `max_age_s`: a read past it starts a refresh.
- `stale_after_s`: past it the answer says `stale`; the default is `max_age_s`.
- `tick_s`: the least time between two refreshes that reads start, so a failing source is not retried on every request.
- `demand_window_s`: with a value, the snapshot also refetches every `tick_s` while it was read within that window. The default, 0, has no tick: the source sees a refresh only behind a read.

`fetch` must raise when it fails. One that swallows the error and returns an empty value has reported an empty value as read. Blocking work goes to the app's own named pool (polling budget rule RB5).

A source that must not be read at startup is left out of `run_all()`: start `run()` on the chosen snapshots instead.
