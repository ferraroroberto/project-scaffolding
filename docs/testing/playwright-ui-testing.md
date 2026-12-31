# End-to-end UI testing with Playwright (didactic)

Personal reference for how I test browser-served apps (Streamlit, Flask, etc.)
in this stack. Captures the *mental model*, the *setup*, and the *reasoning*
behind the choices — not just the commands. If I'm bootstrapping on a fresh
PC, this is the doc I read.

> **Audience.** Me, plus any AI coding agent I hand a project to.
> **Status.** Living reference, not a changelog. Update in place when the
> recipe changes.

---

## TL;DR

- I run **two distinct testing loops**, on purpose. Don't conflate them.
- **Loop 1 = headed, agent-driven, throwaway.** During development, an AI
  agent (Claude Code, Codex CLI, etc.) drives a real Chromium window via
  the Playwright MCP server in `--headed` mode. I watch on screen. Nothing
  is committed.
- **Loop 2 = headless, pytest-playwright, permanent.** Optional. Lives at
  `tests/e2e/`. No LLM in the loop, runs in CI or pre-push, costs $0 per
  run. Only added when a behavior is worth pinning down forever.
- **Why split?** Different audiences (me-now vs future-me), different cost
  models, different lifespans. Mixing them creates either bloated test
  suites or expensive throwaway "tests."

---

## The mental model

Browser testing usually fails one of two ways:

1. **Manual click-through forever** — works, but I burn 10 min after every
   change. Doesn't scale; I skip it and ship bugs.
2. **Big test framework upfront** — invest two days writing Page Objects
   and fixtures, end up with a fragile suite that breaks on every CSS
   tweak. Fix-the-tests becomes its own job.

The fix is recognising that **"I want to verify this change"** and
**"I want to prevent this regression forever"** are different problems,
and they deserve different machinery.

| Aspect       | Loop 1 — Verification              | Loop 2 — Regression                 |
| ------------ | ---------------------------------- | ----------------------------------- |
| Audience     | Me, right now                       | Future-me, six months later         |
| Lifespan     | The conversation, then gone        | Permanent, in `tests/e2e/`          |
| Mode         | Headed (`--headed`), I watch       | Headless, runs in CI                |
| Driver       | AI agent via Playwright MCP        | `pytest-playwright`, no AI          |
| Cost / run   | ~$0.05–$0.25 (model tokens)        | $0 (no model)                       |
| Cadence      | Every change                       | On push / in CI                     |
| Failure mode | Agent loops if I don't cap actions | Suite rots if I don't trim it       |

If a verification flushes a bug *that would silently come back later*,
then — and only then — promote it to Loop 2.

---

## Loop 1 — Headed agent verification (the workhorse)

This is the loop I use 95% of the time. The agent boots the app, opens a
real browser, clicks around, and reports what it saw. I watch the window
because (a) it's reassuring, (b) I catch visual issues the agent's DOM
snapshot would miss, (c) it makes the agent's behavior auditable.

### Why "headed" matters

Headless mode is faster and cheaper, but I can't see what's happening, so:

- I can't tell *why* the agent thinks the page looks wrong.
- I miss visual regressions (alignment, contrast, accidental empty space).
- If the agent gets stuck in a loop, I notice slower.

For *verification*, "I see it work" is worth the small overhead of a
visible Chromium window. For *regression*, no human is watching, so
headless is correct.

### How the agent drives the browser

The cleanest mechanism is the **Playwright MCP server**
(`@playwright/mcp`). MCP (Model Context Protocol) is Anthropic's standard
for exposing tools to AI agents; the Playwright MCP exposes browser
actions (`browser_navigate`, `browser_click`, `browser_snapshot`, etc.)
as callable tools. The agent sees these alongside its built-in tools and
chooses when to use them.

**Key cost-efficiency design choice:** the MCP server returns an
**accessibility tree snapshot** by default, not a screenshot. The a11y
tree is structured DOM text — usually 500–2 000 tokens for a Streamlit
tab. A full-page screenshot, by contrast, can be 5 000–20 000 vision
tokens. **Snapshot first; screenshot only on failure or as final visual
confirmation.**

### Setup per tool

#### Claude Code

```powershell
# Project-scoped (writes .mcp.json in the repo, shareable via git)
claude mcp add --scope project playwright -- npx -y "@playwright/mcp@latest" --headed

# Or user-scoped (just for me, across all projects)
claude mcp add --scope user playwright -- npx -y "@playwright/mcp@latest" --headed
```

First run will download the Playwright MCP package and prompt to install
Chromium (`npx playwright install chromium`). Cached after that.

Verify:

```powershell
claude mcp list
```

Should show `playwright` connected.

#### Codex CLI

Same MCP server, configured via `~/.codex/config.toml`:

```toml
[mcp_servers.playwright]
command = "npx"
args = ["-y", "@playwright/mcp@latest", "--headed"]
```

#### GitHub Copilot CLI

No MCP support at the time of writing. Fallback: the agent runs a small
Python script via shell. Example one-shot the agent can write inline:

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    page = browser.new_page()
    page.goto("http://localhost:8501")
    page.get_by_role("tab", name="Classify").click()
    print(page.get_by_role("table").inner_text())
    browser.close()
```

Less ergonomic than MCP (the agent has to write/read whole scripts) but
functionally equivalent.

### Using it day-to-day

Typical session:

1. Make a code change.
2. Make sure Streamlit is running on `localhost:8501` (boot once, leave it).
3. Ask the agent something like:
   > *"Verify the Local classifier returns rows for the synthetic golden
   > set. Cap at 5 actions, report pass/fail, no screenshot unless failed."*
4. Watch the Chromium window pop up. Agent navigates, clicks, snapshots,
   reports.
5. If it fails, agent screenshots, I look at it, we iterate.

### Rules I follow (and ask agents to follow)

- **Boot the app once.** Don't restart Streamlit between iterations
  unless `set_page_config` or top-level imports changed. Restart cost is
  3–8 seconds × N iterations = real wall-clock waste.
- **Stable widget keys are the contract.** Always set `key=` on widgets
  I plan to assert against. The agent targets them via
  `page.get_by_role(..., name=...)` or `page.get_by_test_id(...)`. A
  rename is a test-breaking change, treat it like renaming a public
  function.
- **Cap actions per cycle.** Tell the agent ≤ 5 actions, then report.
  Stops runaway loops cold. Cheap insurance.
- **Snapshot, don't screenshot.** Reserve screenshots for failure and
  final confirmation.
- **Scope to the change.** "Test the app" → bad. "Verify the Classify
  tab returns rows after upload" → good.
- **Throwaway means throwaway.** Do NOT create `tests/e2e/` files
  during verification. If the verification deserves to live forever,
  that's a deliberate, separate decision (Loop 2).
- **One browser, one context, for the whole walk.** A screenshot walk
  that opens a context per capture can drain the host's ephemeral port
  pool and take every local app down; use the paced, reused browser in
  "One paced, reused browser for every walk" below.

---

## Loop 2 — Headless regression suite (optional)

Don't create this until I have evidence I need it. The signal is usually
"I just re-introduced the same UI bug for the second time." Until then,
it's premature.

### When a verification graduates to a regression test

All three must be true:

1. **Silent breakage would hurt.** Classifier returning wrong rows = yes.
   Tooltip rendering one pixel off = no.
2. **No unit test under `tests/` can catch it.** If a function-level
   test would suffice, write that instead — it's faster, cheaper, more
   focused.
3. **The behavior has stabilized.** I'm not still iterating on it.
   Pinning behavior in flux means rewriting the test on every change.

### Skeleton (only when I actually need it)

```
tests/
  e2e/
    conftest.py          # streamlit_app + page session fixtures
    test_classify.py     # one test per stable behavior
```

`conftest.py` boots its **own disposable** Streamlit once per pytest
session, and **refuses** rather than adopts if the target port is
already occupied — see "Boot-disposable-or-refuse, fail loud" above.
Don't hand-roll this: copy from this repo's own `tests/e2e/conftest.py`
(the `streamlit_app` fixture) and the vendored
`tests/e2e/_e2e_live_guard.py` (manifest key `e2e_live_guard`), which
owns the check-refuse-log policy so it can't drift per project. Shape,
condensed:

```python
import pytest
from playwright.sync_api import sync_playwright

from tests._streamlit_lifecycle import ensure_fresh_streamlit, kill_streamlit_on_port
from tests.e2e._e2e_live_guard import require_disposable_instance

PORT = 8501
LIVE_FLAG_ENV = "STREAMLIT_E2E_LIVE"  # loudly-named opt-in, never opt-out


@pytest.fixture(scope="session")
def streamlit_app():
    require_disposable_instance(PORT, LIVE_FLAG_ENV)  # pytest.exit()s if occupied and not opted in
    base_url = ensure_fresh_streamlit(PORT)
    try:
        yield base_url
    finally:
        kill_streamlit_on_port(PORT)


@pytest.fixture(scope="session")
def page(streamlit_app):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(streamlit_app)
        yield page
        browser.close()
```

A test:

```python
def test_classify_local_returns_rows(page):
    page.get_by_role("tab", name="Classify").click()
    page.get_by_role("button", name="Run local classifier").click()
    page.wait_for_selector('[data-testid="stTable"]')
    assert page.get_by_role("table").locator("tbody tr").count() > 0
```

### Default timeout — make hangs self-name

Playwright's implicit action + navigation timeout is **30 s**. An auto-waiting call — `.click()`, `page.goto()`, `wait_for_selector()` with no explicit `timeout=` — that never settles blocks silently for the full 30 s, and a few stacking inside one test push the run into a multi-minute hang. Under `pytest-timeout`, the test finally aborts as a **black box that never names which wait hung** — forcing replay or log archaeology on a flake that may not recur.

Set an **explicit, bounded, env-tunable default** in conftest instead of inheriting Playwright's implicit 30 s. **15 s is the recommended base** — well under any `pytest-timeout`, generous for a real localhost action, short enough that a stuck wait fails immediately with `TimeoutError: ... waiting for <locator>` and names the hung call. Set it once in an `autouse` fixture so every test inherits it without per-call boilerplate.

Where to set it depends on the fixture shape in conftest:

**Tests using the pytest-playwright `page` fixture directly** — apply it on the page:

```python
import os

_DEFAULT_TIMEOUT_MS = int(os.environ.get("E2E_DEFAULT_TIMEOUT_MS", "15000"))

@pytest.fixture(autouse=True)
def _bound_default_timeouts(page) -> None:
    page.set_default_timeout(_DEFAULT_TIMEOUT_MS)
    page.set_default_navigation_timeout(_DEFAULT_TIMEOUT_MS)
```

**A custom fixture that does `context.new_page()`** (e.g. an `authed_page`) — apply it on the context instead; the default is consulted at action time, so a context-level cap covers every page created from it:

```python
@pytest.fixture(autouse=True)
def _bound_default_timeouts(context) -> None:
    context.set_default_timeout(_DEFAULT_TIMEOUT_MS)
    context.set_default_navigation_timeout(_DEFAULT_TIMEOUT_MS)
```

`expect()` web-first assertions carry their own 5 s default — leave them alone. An explicit `timeout=` on any single call still overrides. Widen for a slow hosted CI runner without a code change: set `E2E_DEFAULT_TIMEOUT_MS=20000` in the workflow env.

**Why:** the implicit 30 s default hid a ~120 s CI e2e hang that was opaque and never named. One adopter already sets an explicit `page.set_default_timeout` with a 30 s × scale-factor variant (`_scaled_page_timeouts`) — satisfies the spirit. The **15 s bounded base is the fleet standard** across all sister repos.

### Bounded WebKit driver teardown

A stale `WebKitNetworkProcess.exe` zombie left behind by a previously-killed
run can wedge the Node driver's *own* exit-time cleanup. The suite's verbose
log shows every test PASSED, but `browser.close()` / `playwright.stop()`
never return — pytest just hangs at 0% CPU after the last test, never
reaching its summary line. `taskkill /F` reports "no running instance" for
these zombies (already-dead, handle-held) and they persist until reboot or
whatever else holds the handle exits.

The fix is a hard wall-clock bound on the session-scoped `playwright` /
`browser` fixture teardown: a watchdog thread force-kills the driver's OS
process if close/stop doesn't return within `E2E_TEARDOWN_TIMEOUT_S` (default
15s — same convention as `E2E_DEFAULT_TIMEOUT_MS` above).

**Key constraint:** Playwright's sync API is greenlet-based and
thread-affine, so the teardown call itself (`browser.close`,
`playwright.stop`) must stay on the *main* thread — calling it from a
background thread raises `greenlet.error: Cannot switch to a different
thread`. The watchdog therefore can't call `close()`/`stop()` for you; the
only thing it can safely do off-thread is force-kill the driver's OS
process, which breaks the pipe the blocked main-thread call is reading from
and turns the hang into an exception Playwright's own `Connection.cleanup()`
already knows how to handle — letting pytest proceed to its summary.

```python
import os
import signal
import subprocess
import sys
import threading
from typing import Callable, Iterator, Optional

import pytest
from playwright.sync_api import Browser, Playwright, sync_playwright

_TEARDOWN_TIMEOUT_S = float(os.environ.get("E2E_TEARDOWN_TIMEOUT_S", "15"))


def _driver_pid(pw: Optional[Playwright]) -> Optional[int]:
    """Best-effort reach into Playwright's private driver-process handle.

    Reaches into `_impl` privates on purpose — there is no public accessor —
    so this degrades to `None` (no forced kill, just a log warning) rather
    than raising if a future Playwright version changes this shape.
    """
    if pw is None:
        return None
    try:
        ctx_mgr = pw.stop.__self__  # type: ignore[attr-defined]
        return ctx_mgr._connection._transport._proc.pid  # type: ignore[attr-defined]
    except Exception:
        return None


def _bounded_teardown(fn: Callable[[], None], label: str, driver_pid: Optional[int]) -> None:
    done = threading.Event()
    timed_out = threading.Event()

    def _watchdog() -> None:
        if done.wait(timeout=_TEARDOWN_TIMEOUT_S):
            return
        timed_out.set()
        if driver_pid is None:
            return
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(driver_pid)],
                    capture_output=True, timeout=10,
                )
            else:
                os.kill(driver_pid, signal.SIGKILL)
        except Exception:
            pass

    threading.Thread(target=_watchdog, name="e2e-teardown-watchdog", daemon=True).start()
    try:
        fn()
    except Exception:
        if not timed_out.is_set():
            raise
    finally:
        done.set()


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    pw = sync_playwright().start()
    yield pw
    _bounded_teardown(pw.stop, "playwright.stop()", _driver_pid(pw))


@pytest.fixture(scope="session")
def browser(playwright: Playwright) -> Iterator[Browser]:
    browser_instance = playwright.chromium.launch(headless=True)
    yield browser_instance
    _bounded_teardown(browser_instance.close, "browser.close()", _driver_pid(playwright))
```

This overrides pytest-playwright's own session-scoped `playwright`/`browser`
fixtures — same fixture names, so the override is picked up automatically
without changing any test. Worst case on a wedge is a leaked driver process,
not a hung suite. Reference implementation: an adopter's
`tests/e2e/conftest.py`.

### Post-run sweep for leaked browser helpers

The watchdog above protects the *current* run's exit path from a
*pre-existing* wedge. It says nothing about the browser's **child**
processes — `WebKitNetworkProcess.exe`, `WebKitWebProcess.exe`,
`WebKitGPUProcess.exe` — which the driver spawns per context and which can
outlive the run. That gap let 31 stray `WebKitNetworkProcess` entries pile
up on the fleet host over a single week, three of
them holding a worktree directory as their working directory and blocking
`git worktree remove` with a "busy" error nobody could explain.

**Measure before you sweep — but measure the right thing.** Probing those
strays with `OpenProcess` + `GetExitCodeProcess` returns **exit code 0**.
Reading that as "they had already exited cleanly" and stopping there is
the single most expensive mistake available here
— see "An exit code is not an exit" below.

The half that is true: Windows really does keep a genuinely-exited process's
object alive until the last handle to it closes, and such an object still
shows up in `tasklist`, WMI `Win32_Process`, and bulk `Get-Process` — while
`taskkill`, `Stop-Process`, and `Get-Process -Id <pid>` all correctly answer
*no such process*. That contradiction is not a mystery, it is the definition
of a Windows zombie, and it is why "the orphan can't be killed" reports keep
recurring. **A zombie is not a leak**: it holds no sockets and no CPU, only a
process object (WMI still reports its last known ~27 MB working set, which is
what makes it look alive). It goes away when the handle holder exits — or at
reboot. Identifying that holder needs `SeDebugPrivilege`; from an unelevated
session `DuplicateHandle` is denied on most system processes, so report the
holder as **unknown** rather than guessing.

**And measure the cascade before assuming it's broken.** On Playwright 1.61 /
WebKit 2311 none of these abort shapes left a *live* helper behind — the Node
driver notices its stdio pipe close and tears the browser tree down, and the
helpers exit when their browser-main process dies:

| Abort shape | Live helpers left | Wedged helpers left |
|---|---|---|
| Clean `context.close()` + `browser.close()` + `playwright.stop()` | none | none |
| `Stop-Process -Id <pytest pid>` (single PID, no tree) | none | none |
| `taskkill /F /PID <browser main>` (no `/T`) | none | none |
| `taskkill /F /T /PID <driver pid>` (the watchdog's own kill) | none | **yes — see below** |

The second column is the correction. "No live helper" was measured
correctly and is not the same claim as "no residue": tree-killing the driver
kills each browser out from under its own helpers, and a helper killed that
way can wedge *inside* termination — permanent, unkillable, and still holding
its working directory. A repo whose teardown watchdog force-kills the driver
tree (one adopter does) manufactures these routinely; one that never
force-kills does not.

So a sweep's job is **not** to compensate for a broken cascade on the current
stack; it is to reclaim whatever a *future* stack, a hard host kill, or an
older pinned browser build leaves behind — and to say plainly which residue
is unkillable rather than failing the gate over it.

#### An exit code is not an exit

`GetExitCodeProcess` returning a real code does **not** mean the process has
finished dying. Measured on the fleet host against 53 live
`WebKitNetworkProcess.exe` entries, every one of which a naive exit-code sweep
classified as a harmless `zombie`:

| probe | reports |
|---|---|
| `GetExitCodeProcess` | `0` — "exited" |
| `GetProcessTimes` exit time | `0` — **never exited** |
| Toolhelp32 `cntThreads` | `1` — **live thread** |
| `ReadProcessMemory` on its PEB | **succeeds** — address space intact |
| `CurrentDirectory.DosPath` | a real worktree path |
| `taskkill /F /T` · `Stop-Process -Force` | "There is no running instance of the task" |

These are processes **wedged inside termination**: `ExitStatus` is set, so
every Win32 accessor answers "gone", but a thread never finished dying and the
**cwd handle is still held**. They are unkillable *and* still pinning a
directory — the one state that makes `git worktree remove` fail as "busy", and
exactly the state an `exited → zombie` shortcut swallows before cwd is ever
consulted. Of those 53, **39 were rooted in a repo checkout**; six empty,
undeletable worktrees had accumulated over four days while the sweep reported
`zombie=39` and exited green.

**`GetProcessTimes`'s exit time is the discriminator.** The kernel stamps it
only once the process has genuinely finished dying, so:

```python
def liveness(exit_code: int | None, exit_time: int | None) -> str:
    if exit_code is None:               return STATE_UNKNOWN
    if exit_code == STILL_ACTIVE:       return STATE_RUNNING   # exit time is 0 here too
    if exit_time is None:               return STATE_UNKNOWN
    return STATE_EXITED if exit_time > 0 else STATE_WEDGED
```

Liveness is therefore a **tri-state plus unknown**, never a bool, and a wedged
helper gets its cwd read (its PEB is intact) and its own verdict. Reporting is
all a sweep can do about one — see "Don't fight the wedge" below for the fix
that stops them mattering, and "Freeing a pinned directory" for the remedy when
one already pins something.

**The pattern — classify, then kill only what all three facts allow.** A kill
needs the process to be really running, its parent to be dead (a *live*
parent means an in-flight session: an agent's headed verification loop, a
sibling job), and its working directory to be under the path this run owns.
Anything the sweep can't establish gets its own verdict; nothing is ever
folded into "killed" or "clean". Never kill by image name alone — that is the
same discipline as the shared-Chrome-profile rule (never kill a live holder)
and the tray-restart rule (never a blanket process-name kill).

```python
VERDICT_KILLED = "killed"
VERDICT_ZOMBIE = "zombie"                       # really exited; nothing to kill
VERDICT_WEDGED_PINNING = "wedged:pins-scope"    # unreapable AND holds this scope
VERDICT_WEDGED_ELSEWHERE = "wedged:out-of-scope"
VERDICT_WEDGED_CWD_UNKNOWN = "wedged:cwd-unknown"
VERDICT_STATE_UNKNOWN = "skipped:state-unknown" # liveness not established
VERDICT_PARENT_ALIVE = "skipped:parent-alive"   # someone's live session
VERDICT_OUT_OF_SCOPE = "skipped:out-of-scope"   # a sibling checkout's helper
VERDICT_CWD_UNKNOWN = "skipped:cwd-unknown"     # unknown, so hands off


def classify(process: HelperProcess, scope: Path) -> str:
    if process.state == STATE_UNKNOWN:
        return VERDICT_STATE_UNKNOWN
    if process.state == STATE_EXITED:
        return VERDICT_ZOMBIE
    if process.state == STATE_WEDGED:
        # No kill either way — a wedge is unreapable. The cwd decides how
        # loudly it is reported, not what is done to it (#236).
        if process.cwd is None:
            return VERDICT_WEDGED_CWD_UNKNOWN
        return (
            VERDICT_WEDGED_PINNING
            if path_is_within(process.cwd, scope)
            else VERDICT_WEDGED_ELSEWHERE
        )
    if process.parent_alive:
        return VERDICT_PARENT_ALIVE
    if process.cwd is None:
        return VERDICT_CWD_UNKNOWN
    if not path_is_within(process.cwd, scope):
        return VERDICT_OUT_OF_SCOPE
    return VERDICT_KILLED
```

Kill by **tree**, never by single PID — `/T` is what reaches the descendants
a bare `Popen.kill()` cannot (same semantics as `fleet-config`'s
`claude_progress.py:_kill_process_tree()`):

```python
subprocess.run(
    ["taskkill", "/F", "/T", "/PID", str(pid)],
    capture_output=True, timeout=10,
    creationflags=subprocess.CREATE_NO_WINDOW,
    check=False,
)   # returncode 0 == killed, 128 == already gone; both are the desired end state
```

**Working directory is how you attribute a helper to a checkout.** Helpers
inherit the pytest process's cwd, so a run inside `…/repo-wt-203` leaves
helpers whose cwd is `…/repo-wt-203` — which is exactly why they block that
worktree's removal, and exactly what "Don't fight the wedge" below stops
happening. There is no Win32 accessor for another process's cwd; the
practical route is
`NtQueryInformationProcess(ProcessBasicInformation)` → `PEB` →
`RTL_USER_PROCESS_PARAMETERS.CurrentDirectory.DosPath`, read with
`ReadProcessMemory`. On x64 that is `PEB + 0x20` for `ProcessParameters` and
`+ 0x38` for the `CurrentDirectory` `UNICODE_STRING` (its `Buffer` pointer 8
bytes further in). Treat the reach as best-effort — degrade to `None` and
report `skipped:cwd-unknown` rather than raising, exactly like `_driver_pid()`
above.

**Wire it as a session hook, not a fixture finalizer** — it must run after
*every* fixture, including pytest-playwright's own session-scoped `browser`,
has torn down, or it will be inspecting a browser that is still legitimately
running:

```python
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    result = sweep_browser_helpers(REPO_ROOT)
    print(f"\n{result.summary()}")
    for entry in result.killed:
        print(f"  reclaimed leaked helper: {entry}")
```

Advisory by design: it reports and never changes `exitstatus`. Neither an
unkillable zombie nor a wedge is a test failure, and a gate that goes red over
one trains people to ignore it. A wedge that pins *this* checkout is still
printed by name — nothing can reap it, so the `git worktree remove` that
follows will fail and the reader needs to know why:

```python
    for entry in result.pinning_scope:
        print(f"  UNREAPABLE, pins this checkout: {entry}")
```

Reference implementation: this repo's `tests/e2e/_browser_sweep.py`
(stdlib-only, `mypy --strict`, proven by `tests/unit/harness/test_browser_sweep.py`),
vendorable byte-identical in the same shape as `_e2e_live_guard.py` — the
scope path is the only call-site argument. It also runs standalone, which is
the thing to reach for when `git worktree remove` fails as busy:

```powershell
& .\.venv\Scripts\python.exe tests\e2e\_browser_sweep.py <root>\my-repo-wt-203 --dry-run
```

Two deliberate limits. Chromium is **not** swept: its helpers are plain
`chrome.exe`, and the fleet's shared-Chrome-profile convention forbids
touching anything that might be the user's own browser — only WebKit's
unambiguously-Playwright image names are in the sweep set. And on non-Windows
the sweep returns `supported=False`, which reads as **unknown**, never as a
clean bill of health.

### Don't fight the wedge — start the driver from a neutral cwd

Reclassifying a wedge only improves the *reporting*. Nothing can reap one, so
the sweep can never free the directory a wedged helper pins. **The fix is to
stop helpers rooting in the checkout in the first place.**

Everything Playwright spawns inherits a working directory: the Node driver
takes pytest's (`playwright/_impl/_transport.py` passes no `cwd`), each browser
takes the driver's, and each helper takes the browser's. Run the suite from
`<repo>-wt-<N>` and that whole tree roots itself in the worktree the run is
expected to delete afterwards. Start the driver from `%TEMP%` instead and a
wedged helper pins a directory nobody wants to delete:

```python
@contextmanager
def _neutral_driver_cwd() -> Iterator[str]:
    original = os.getcwd()
    neutral = tempfile.gettempdir()      # NOT mkdtemp(): a per-run temp dir
    os.chdir(neutral)                    # would become unremovable the same way
    try:
        yield neutral
    finally:
        os.chdir(original)               # only the *spawn* needs it


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    with _neutral_driver_cwd():
        pw = sync_playwright().start()
    try:
        yield pw
    finally:
        pw.stop()
```

Same fixture name as pytest-playwright's own, so the override applies without
touching a single test (pytest-playwright's version is these four lines minus
the `with`). The driver's working directory is fixed at spawn and is what every
later `launch()` inherits, so the caller's cwd is restored immediately and
pytest carries on from the checkout as before. A repo that also runs the
bounded-teardown watchdog above composes the two in one override — neutral cwd
around the `start()`, `_bounded_teardown` around the `stop()`; they touch
opposite ends of the same fixture and neither replaces the other. In fact the
watchdog is what makes this fix load-bearing: force-killing the driver tree is
precisely what leaves a helper wedged.

Verified in one adopter: a full 302-execution run in a worktree
produced 5 fresh wedged `WebKitNetworkProcess` helpers; all five rooted in
`%TEMP%`, and the worktree tore down clean. The same run pre-fix left 4 helpers
rooted in the worktree and `remove-worktree` returned `rc=1 Worktree NOT
removed`.

Pin the arrangement with a test, not with prose —
`tests/e2e/_cwd_isolation_checks.py` (a case of `test_harness_helpers.py`) asserts that neither the driver nor
any live helper holds a cwd under the checkout. A wedge itself is a
load-sensitive teardown race and cannot be reproduced on demand; the *rooting*
that turns one into a permanent pin is deterministic and cheap to check while a
browser is live.

### Freeing a pinned directory — rebooting the host is not the remedy

For a pin already on disk, a wedged process's cwd handle can be closed out from
under it: read `RTL_USER_PROCESS_PARAMETERS.CurrentDirectory.Handle` from its
PEB (x64 offset `params + 0x48`, right after the `DosPath` `UNICODE_STRING`),
then `NtDuplicateObject(source, handle, NULL, NULL, 0, 0,
DUPLICATE_CLOSE_SOURCE)`. Verified against six real pinned worktrees — every
close returned `STATUS_SUCCESS`, every directory deleted immediately, host
still up. That supersedes "reboot the fleet host", which was the previously
prescribed remedy and let the directories come straight back.

Two guards are what make it safe, and neither is optional:

- **Refuse outright on a *live* holder.** Yanking the cwd handle out of a
  healthy process corrupts a running browser or build. Act only on a process
  proven wedged — Win32 reports it exited *and* `GetProcessTimes` reports no
  exit time. A holder that cannot be inspected is `UNKNOWN`, never folded into
  "clear". Same rule as the shared-Chrome-profile and safe-restart conventions.
- **Verify by asking the filesystem, not by re-reading the PEB.** Closing the
  handle leaves the cwd *string* behind, so a PEB re-read still reports a pin
  that is already gone. Check for `DELETE` access on the directory instead.

Working implementation to copy from: one adopter's
`scripts/unpin_directory.py` (stdlib + `ctypes`, no repo imports;
`<path>` reports, `<path> --close` frees). This scaffold does not ship one —
the driver-cwd fix above means a repo that adopts it stops creating pins, and
an operator script for pins created by something else is worth vendoring only
once a second repo needs it.

### Keeping the harness off the loopback port pool

A browser that loads a local page opens loopback TCP connections to the harness server, and every connection that closes leaves its (ephemeral port, server port) pair in TIME_WAIT for minutes. On Windows a `connect()` that lands on such a pair fails as `net::ERR_ADDRESS_IN_USE` instead of trying another port, so the chance that the next page load fails grows with the number of connections already made to that one server. A suite that gives every case a fresh browser context makes it worse: a fresh context starts with an empty HTTP cache, so the same gallery re-requests every module and stylesheet each time, and a second lane gating on the same host adds its own. The symptom is an intermittent `ERR_ADDRESS_IN_USE` on whichever page happens to load next, unrelated to the diff, and the same files failing on an unchanged `main`.

The pattern, in the order that pays:

1. **Measure before changing anything.** Sample `netstat -ano -p tcp` every 200 ms on a thread while the suite runs and count the *distinct new* loopback pairs seen in TIME_WAIT, excluding the pairs present at the start. Idle the same probe for the same duration to get the host's background rate (other local apps), and subtract it. Group the new pairs by port: a number concentrated on one port is the harness server.
2. **Answer static GETs inside the context, not over a socket.** The server hands the harness directory out unchanged, so a context route can answer an existing file's GET from disk with the Content-Type the server would send, and open nothing. Anything else (a POST, a redirect, a missing file, a directory) falls through to the real server, so its behaviour is untouched. The vendored `tests/e2e/_loopback.py` (manifest key `e2e_loopback`) does it: `serving(port, directory)` declares what a harness server serves, `routing_every_context()` wraps `Browser.new_context` for the session so every context (the `page` fixture, a per-case helper, a module's own phone context) gets the route, and `STATS` counts how many routed requests were answered from disk and how many went to the socket. Run it from one session-scoped autouse fixture rather than at each place a context is made: a context created by code written later is covered without remembering to ask.
3. **Serve the rest over HTTP/1.1.** The stdlib `SimpleHTTPRequestHandler` defaults to HTTP/1.0 and closes the connection after every response, one socket per request. Set `protocol_version = "HTTP/1.1"` on the harness handler so what still reaches the server reuses its connections.
4. **Name the failure.** `_loopback.py` also carries two pytest hooks (`pytest_runtest_makereport`, `pytest_terminal_summary`) that re-export from `conftest.py`. A failure whose text contains `ERR_ADDRESS_IN_USE` leads with `PORT POOL EXHAUSTED`, and the run ends with a section of that name listing the affected tests, so a gate reader sees a host-capacity problem, not a page defect.

Keep a context per case where the case needs isolation: the route removes the connection cost, not the isolation. Never change the machine's dynamic port range or `TcpTimedWaitDelay` to make a suite pass; those are host-level settings and the harness must work without them. Polling a service in a loop (a version endpoint every half second) is the same problem one layer down: reuse one connection, or poll less often.

Measured on this scaffold's full e2e run, the same probe on the same host before and after (the host's background traffic is the same in both):

| | Before | After |
| --- | --- | --- |
| New loopback TIME_WAIT pairs for the run | 7,150 | 576 |
| of those, to the harness static server | 5,971 | 0 |
| Run time | 347 s | 157 s |
| Result | 5 failed with `ERR_ADDRESS_IN_USE` or the page timeouts it causes | 16 passed |

The 576 is the host's background traffic: the same probe over an idle 180 s counted 675 new pairs, on the same three ports of other local apps. Two such runs at once, and a third straight after, finished with no `ERR_ADDRESS_IN_USE`.

### One paced, reused browser for every walk

The loopback section keeps the *suite* off the port pool. A capture or design walk is code outside the suite: a script an agent writes to screenshot every view of a disposable instance, a design-review pass, a docs capture. It has the same cost and none of the protection. A walk that opens a fresh browser or context per screenshot starts each one with an empty HTTP cache, so every module and stylesheet is fetched again; one such script left a few hundred sockets in TIME_WAIT on one port, and because every local web app on the host draws from the same ephemeral pool, the whole fleet's ports went down for minutes (Windows logs it as event Tcpip 4231).

The rule, for every walk, in either loop:

- **Never a new browser or context per capture.** One browser, one context, one page, reused for every capture. State is cleared with `page.goto`, `context.clear_cookies()` or `storage_state`, not with a new context. A case that genuinely needs a clean cache or a fresh storage state per pass says so in an exempt marker (see below).
- **Parallelism is bounded and stated.** More than one page open at once is an explicit `max_parallel` (default 1, hard cap 4) in the walk's own call, never a thread pool or a `gather` over `new_context()`.
- **Any walk uses the helper.** The vendored `tests/e2e/_paced_browser.py` (manifest key `paced_browser`) is the one shape: it opens one context from a browser you launched once, waits for network idle between captures, pauses while TIME_WAIT on the target port is above a budget (default 40) and reports the peak at the end.

```python
from tests.e2e._paced_browser import launch_paced_walk

with launch_paced_walk(8501, context_kwargs={"viewport": {"width": 390, "height": 844}}) as walk:
    for name, url in views:
        walk.visit(url)                     # pause if the pool is hot, load, wait for idle
        walk.page.screenshot(path=f"{name}.png")
# INFO paced walk: peak TIME_WAIT on port 8501: 12 (budget 40); 0 pause(s) totalling 0s; 1 page(s) ...
```

Inside a pytest suite the `browser` fixture is the browser, so `with paced_walk(browser, port) as walk:` gives the same context and pacing. `walk.extra_page()` returns a further page in that context and raises `ParallelCapExceeded` past `max_parallel`; `walk.settle()` is the idle-and-budget check for a page you drove yourself; `walk.report()` is the cost line. The TIME_WAIT count is the number of `netstat` lines in that state with the port at either end. A count that cannot be read is reported as NOT CONFIRMED, never as zero, and `strict=True` refuses to walk unmeasured. A port that stays above the budget for the whole `pause_timeout_s` raises `PortPoolBusy`, a failure that names the host, not the page.

Never change the machine's dynamic port range or `TcpTimedWaitDelay` to make a walk pass: those are host-level settings and the owner's call.

The conventions ratchet backs the rule: its `browser-per-iteration` rule fails a `new_context(`, `browser.new_page(` or `launch(` inside a loop body, in a script or a test, against a committed baseline (see [conventions-ratchet.md](../ratchets/code/conventions-ratchet.md)). A pass that legitimately needs its own clean context, a table of payloads that must each start unauthenticated, takes `# browser-per-iteration-exempt: <reason>`; a retry that waits out a locked profile does too.

### Running it

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/e2e/
```

POSIX:

```bash
./.venv/bin/python -m pytest tests/e2e/
```

### Rules

- **Join background work, don't poll for it.** A test that starts a thread, a pool
  call or an asyncio task joins it before asserting: [join-not-poll](../processes/join-not-poll.md).
- **Keep it small.** Target < 15 tests total. If I'm tempted to add
  a 20th, delete two first. **Count collected pytest nodes, not `def`s** —
  a parametrized matrix multiplies, and `/e2e-audit` measures the ratio
  in nodes. Corollary: when a fixture is swept across a viewport/theme
  matrix, assert **all** of its contracts in one test node per leg
  rather than one node per (contract x leg). The per-contract split
  re-loads the same page N times to re-prove facts that are fixed-pixel
  or static-config — collect the outcomes in a list and assert once, so
  every contract is still reported by name (`tests/e2e/test_geometry_helper.py`
  is the worked example).
- **One collected test per contract, many cases inside it.** A component
  contract or user flow with several independent checks is one test whose
  checks run as cases (`tests/e2e/_cases.py`): each case opens its own
  fresh setup (the `new_page` / `new_gallery` fixtures give a new browser
  context per case, so no theme, storage, route, init script or fake
  clock leaks between cases), a failing case is recorded and the rest
  still run, and the test fails once naming every failed case with its
  traceback. This keeps the node count at one per contract without
  giving up isolation or the per-check report; every module in this
  scaffold's `tests/e2e/` follows it.
- **No Page Object Model.** Too much ceremony at this scale.
- **One shared fixture.** Don't build a framework until I have three
  tests that need the same helper.
- **Boot-disposable-or-refuse, fail loud.** The session fixture should
  boot its **own** disposable instance — and any service dependencies (a
  separate API process, a worker, a PTY host) — on a free port, and
  **refuse** (`pytest.exit`, naming the opt-in flag) rather than
  adopting an already-listening one; a bare `pytest tests/e2e` must
  never silently drive a live app the harness didn't start.
  Boot failure is a **hard failure** (never `pytest.skip`) — a suite
  that skips on a missing server reports green on a build it never
  tested. The real `tests/e2e/conftest.py` + the vendored
  `tests/e2e/_e2e_live_guard.py` (manifest key `e2e_live_guard`) are the
  reference implementation of this pattern for the single-process
  Streamlit case; `uvicorn` / `flask run` are the same shape, and a
  multi-process app boots each dependency the same way.
- **Don't gate commits on it.** Run on push or in CI, never in
  pre-commit. Slow pre-commit hooks train me to bypass them.
- **Delete with the feature.** When I remove a feature, remove its
  e2e test in the same commit.

### Isolating stateful hosts (never adopt-and-mutate)

The "boot-disposable-or-refuse, fail loud" rule above defaults to a
harness-owned disposable instance and refuses an occupied port outright
— but a project can still opt in (`STREAMLIT_E2E_LIVE` or equivalent) to
*reclaiming* that occupied port instead of refusing. Reclaiming is safe
*only* because a Streamlit/Flask/uvicorn dev server is stateless and
cheap to restart — killing and relaunching a live one costs nothing if
the suite happens to touch it. That assumption breaks the moment a
project grows a long-lived, **stateful** child process that owns the
user's real work: a worker with in-flight jobs, a PTY host, a
session-host holding live shells.

This bit one app for real: its pre-ship e2e
gate adopted the live tray's session-host on its fixed port — the same
one holding the user's actual Coding sessions — instead of spawning its
own throwaway instance. Its destructive kill-tests then targeted "the
first session in the list" rather than the session the test itself had
created. Because the gate had adopted the user's live host, "first in
the list" was the user's own session — including, on one run, the very
session that had launched the gate. The user had to restart three
times before the pattern was understood.

Two rules, going forward:

1. **Isolate, don't adopt, anything stateful.** Adopt-or-autoboot stays
   correct for a stateless webapp. For any host that owns user
   state or child processes, the harness spawns its **own disposable
   instance on a free port** and injects that port into the dependent
   process (an env override) — it never reuses the live fixed port.
   Litmus test: *is the thing I'm adopting holding work the user would
   be upset to lose?* If yes, isolate.
2. **Destructive tests target only what they created.** A test that
   stops/kills/tears down must snapshot the pre-existing ids *before*
   acting and scope its kills to the delta it spawned — never `.first`
   or "whatever's in the list." On a shared or adopted host, the first
   item in that list is the user's, not the test's.

This mirrors the tray-restart safety story in `docs/processes/windows-tray.md`
(detach + re-adopt so `taskkill /T` can't walk into the user's
children): the *restart* path was made session-preserving, and the
*validation* path has to meet the same bar. This scaffold's own
`tests/e2e/conftest.py` never hits this trap today — its `streamlit_app`
fixture always force-kills-then-boots on a dedicated e2e port (8766 and up, one per xdist worker,
distinct from the dev port), and Streamlit itself holds no user state
worth preserving — but the two rules above are what to reach for the
day a scaffold-derived project grows its first stateful child process.

### Isolating the runtime-data folder (`<APP>_DATA_DIR`)

An app that persists state through `runtime_db_path(app, filename)` (`src/runtime_data.py`) writes under `<root>/<app>/` — `C:\sqlite\<app>\` on the owner's machine. A harness that boots the app therefore writes its test traffic into the owner's real files unless it redirects that folder. The vendored usage log is the fleet-wide case: every page visit the suite makes becomes a row in the real `usage.sqlite3`, which then feeds `/design-review` and the foreground-time numbers as if a person had used the app.

**The rule: any harness that spawns the app sets `<APP>_DATA_DIR` to a per-run temp folder, on every spawn.**

- Build the variable name with `app_dir_env_var(<app>)` from `src.runtime_data`, never a literal — the slug-to-name mapping (`-` → `_`, upper-cased) stays in one place.
- Create the folder fresh per run (`tmp_path_factory`, `tempfile.TemporaryDirectory`, or `mkdtemp` with an exit hook) and pass it in the child's `env`; the same goes for the unit-test process (set it in the root `conftest.py` before the app module is imported, because a router built at import time resolves its path then).
- **Remove it when the run ends.** A bare `tempfile.mkdtemp(...)` leaves one folder per run in the host's temp folder, and git writes object files read-only, which Windows refuses to delete, so the removal clears the read-only bit first. A run that leaks a folder or two per gate run leaves hundreds of thousands in a month; the temp leak guard ([temp-leak-guard.md](../ratchets/testing/temp-leak-guard.md)) names them.
- **A legacy full-path override alone is not enough.** `TELEMETRY_DB_PATH`-style variables name one file; a database added later through `runtime_db_path(app, filename)` without `env_var=` is not covered, and nobody notices because the suite stays green. `<APP>_DATA_DIR` catches every file of the app at once, so keep setting the legacy overrides if the tests read them, and add the directory variable on top.
- Never clean or rewrite the real folder to undo a past leak — existing test rows stay; this rule only stops new ones.

```python
import atexit
import os
import shutil
import stat
import subprocess
import sys
import tempfile

from src.runtime_data import app_dir_env_var


def remove_tree(path: str) -> None:
    """Delete a temp folder; clear the read-only bit first, which git sets and Windows will not delete."""
    for folder, dirs, files in os.walk(path):
        for name in (*dirs, *files):
            os.chmod(os.path.join(folder, name), stat.S_IRWXU)
    shutil.rmtree(path, ignore_errors=True)


data_dir = tempfile.mkdtemp(prefix="my-app-e2e-data-")
atexit.register(remove_tree, data_dir)  # removed when the harness exits, a failed run included
env = {**os.environ, app_dir_env_var("my-app"): data_dir}
proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.webapp.server:app", ...], env=env)
```

Inside a fixture, `tmp_path_factory.mktemp("data")` needs no hook: pytest owns that folder. The exit hook is for a folder made at import time, such as the root `conftest.py` redirect above.

**This scaffold's own harness complies by spawning nothing that resolves runtime data.** `tests/e2e/test_vendored_usage_log.py` serves the vendored router in-process over an explicit temp path (`usage_router(tmp_path / "usage.sqlite3")`, never `runtime_db_path`), and the Streamlit example app that `ensure_fresh_streamlit` boots persists nothing through `runtime_data`. The day a scaffold harness boots something that calls `runtime_db_path`, it sets `<APP>_DATA_DIR` as above.

### Synthetic host identity (`synthetic_host`)

A test that reads the machine's account name, home folder or interpreter path passes on the developer's machine, because there the real value is the expected one, and fails on every other host: a macOS nightly rendered the account name in WebKit, another asserted on a Windows interpreter path. **The rule: tests read host identity only through the vendored `tests/host/_synthetic_host.py` (manifest key `synthetic_host`).**

- Unit tests take the `synthetic_host` fixture (registered once in `tests/conftest.py`). It points the account and home variables at a fake home under `tmp_path` and returns `SyntheticHost(account, home, python)`; a test that displays or asserts on an interpreter path uses `synthetic_host.python`, while spawning still goes through `sys.executable`.
- The harness boots the app under test with `env=synthetic_host_env(os.environ, root)`, so the app sees the same fake account and home. The screenshot privacy check in `tests/e2e/_shot.py` then fails a page that shows `SYNTHETIC_ACCOUNT` in any spelling, as well as one that shows the real home: an app that renders the account name fails on Windows before merge, not first on another host.
- The synthetic home applies only to fixture users and the booted app, never to the whole gate: git, pip and the Playwright browser install read their settings from the real home.
- The conventions ratchet's `host-identity` rule flags a test that reads the host directly; a deliberate privacy check or live-install guard takes `# host-identity-exempt: <reason>`. Rule and limits: [conventions-ratchet.md](../ratchets/code/conventions-ratchet.md).

This scaffold's `ensure_fresh_streamlit` (`tests/_streamlit_lifecycle.py`) boots the example app that way.

### Mobile projection (phone-first apps only)

If the app's primary surface is a phone, add a second projection:
**WebKit** with a Playwright device descriptor (iPhone / Android —
viewport, user-agent, touch, scale). WebKit shares the iOS Safari
rendering + JS engine, and the descriptor gives the phone's viewport.

**Run it only where the engine or the viewport changes the outcome**:
layout and geometry, touch targets, the
nav, the composer and keyboard input, safe-area. Functional tests
(routes, polling, payloads, menus, readbacks, dialogs with no geometry
and no engine branch) run on **one** engine. Pin them with a fixture or
marker (such as `chromium_projection_only`), and keep the
projection always-on for the tests that qualify, so it can't be
forgotten there.

Why not the whole suite. One app measured it:

- 0 WebKit-engine product bugs in 400 merged PRs. Of 32 WebKit-only
  reds, one was an engine-independent race that the slower engine
  showed first; the rest were test bugs, flakes or load.
- WebKit was 61% of browser time (1212 s against 762 s for Chromium
  over 310 nodes each).
- iOS-specific bugs don't reproduce in desktop WebKit anyway: the
  headless projection can't see `env(safe-area-inset-*)` or
  installed-PWA geometry, and the phone-visible bugs
  of that window were found on the device. The real iPhone check stays
  on-device.

What the rule gives up: WebKit-only JS behaviour in functional flows (a
Safari-divergent API on a path only a behavioural test drives), and the
slower engine exposing a race first. A test that later gains a layout
assertion moves back to both engines. fleet-config's `/e2e-audit`
reports `projection_fit`, the tests that pay for the second projection
without any engine or viewport signal.

WebKit-on-Windows is not real iOS (no iOS shell, no real WKWebView
limits, no Apple keyboard). For the residual shell-only bugs, attach PC
DevTools to a real phone with `ios-webkit-debug-proxy`. Playwright
cannot drive real iOS Safari — only its bundled WebKit and the macOS
iOS Simulator.

### Page-width (horizontal-overflow) assert (phone-first apps only)

A real-device bug (in one fleet app) shipped a
page-wide horizontal scroll that **every other check missed**: token
lint was clean, component contracts passed, the phone-viewport
screenshot sweep "looked fine", and the full pytest+Playwright e2e
suite was green. Root cause was a `display: grid` stack container
(pane/pane-body/list wrapper) with an implicit or bare `1fr` track — a
no-wrap or scrollable child's min-content propagated up through the
chain of grids, so the page grew past the viewport (fix: pin the
track to `grid-template-columns: minmax(0, 1fr)`, the design.md
convention).

**Why the screenshot sweep missed it:** `full_page=True` captures the
entire scrollable area — an overflowing page just renders as a
*wider image*, not a visible defect. The only reliable check is a
measured assert, not a look.

The reusable check — run it per key view, at ≥2 phone widths, on both
engines (both reproduced the real bug):

```python
import pytest

PHONE_WIDTHS = [390, 430]  # iPhone mini / Pro Max class widths
KEY_VIEWS = ["/", "/settings"]  # this app's own key views


@pytest.mark.parametrize("width", PHONE_WIDTHS)
def test_no_horizontal_overflow(page, streamlit_app, width, browser_name):
    """No key view may grow past its own viewport at phone widths.

    full_page=True screenshots can't catch this (see module docstring in
    playwright-ui-testing.md #126) — only a measured scrollWidth assert
    does. Run with `--browser chromium --browser webkit` so both engines
    are covered; a real device bug reproduced on both (PR #64).
    """
    page.set_viewport_size({"width": width, "height": 844})
    for view in KEY_VIEWS:
        page.goto(streamlit_app + view)
        viewport_width = page.evaluate("window.innerWidth")
        doc_width = page.evaluate("document.documentElement.scrollWidth")
        body_width = page.evaluate("document.body.scrollWidth")
        assert doc_width <= viewport_width, (
            f"{view} @ {width}px/{browser_name}: "
            f"documentElement.scrollWidth={doc_width} > innerWidth={viewport_width}"
        )
        assert body_width <= viewport_width, (
            f"{view} @ {width}px/{browser_name}: "
            f"body.scrollWidth={body_width} > innerWidth={viewport_width}"
        )
```

Run both engines explicitly (pytest-playwright defaults to Chromium
only):

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/e2e/test_page_width.py --browser chromium --browser webkit
```

Adapt `KEY_VIEWS` to the app's own key-views list (the same list a
`## UX surface` block's `ux-full` sweep uses). This is a reference
snippet, not something this scaffold wires into its own suite (it has
no phone-first app) — a per-app adoption is a separate, deliberate
decision, same as any other Loop 2 promotion. The canonical measured
form of this check is now `assert_no_horizontal_overflow` in the
rendered-geometry helper below — vendor that instead of re-inlining the
snippet; the war story above stays as the *why*.

### Rendered-geometry design-conformance helper

`tests/e2e/_geometry.py` is the canonical implementation
of the fleet design contracts that are **rendered-DOM facts no static
scan can prove** — the rendered leg of the `design.md` canon that
fleet-config codified statically in `design_lint.py`. A clean
static lint proves authored tokens and markup; these checks prove
what the browser actually laid out:

- `effective_rect(locator)` / `effective_rects(locator)` — visual
  bounding box plus the `::before`/`::after` negative-inset hit-area
  expansion (the `.hit-target` pattern the vendored `switch`,
  `range-tab`, and `modal` components use). The insets count from the
  padding box, so each side grows by the negative inset less that side's
  border width. Zero matches raise —
  a selector typo must fail loud, never read as conformance.
  The in-page measurement behind them is the public
  `EFFECTIVE_RECT_JS` (`_EFFECTIVE_RECT_JS` stays as an alias).
  fleet-config's `/design-review` imports it from this checkout,
  so keep the name and its returned keys stable.
- `assert_min_target(locator, min_px=44)` — every match's *effective*
  width AND height meet the spec's `components.hit-target.min`.
- `assert_no_overlap(locators)` — O(n²) pairwise sweep over effective
  rectangles; adjacent compact controls may each reach 44px by
  invisible expansion, but the expanded rectangles must never
  intersect.
- `assert_unpainted(page, locator)` — every match is a plain glyph at
  rest: transparent fill, no background image, zero border width on all
  four sides, no box-shadow, read from `getComputedStyle` with
  `document.documentElement.dataset.theme` stamped to `light` and then
  `dark` (the original theme is restored in a `finally`). Zero matches
  raise. Move the pointer off the control first when its hover state
  paints. This is the rule a row verb, a copy control or any
  icon-button must keep; the vendored-component harnesses call it
  instead of carrying their own copy.
- `assert_no_horizontal_overflow(page)` — the measured
  `scrollWidth <= clientWidth` guard (generalizes the snippet above).
- `assert_clearances(body, header=..., footer=..., min_px=16)` — an
  open sheet's scrolling body clears its pinned header and footer:
  scrolled to the top, the first visible child sits at least `min_px`
  (`--space-md`) below the header; scrolled to the end, the last sits at
  least that far above the footer's divider; the body's left and right
  padding, and each block-level child's insets, match. Pass `None` for
  an edge the sheet does not pin; a body with no visible child raises.
  Call it from the e2e test that already opens each sheet, in its empty
  state (a lone control, the case that goes flush) and a populated one,
  at phone width, both themes. Token lint and screenshots cannot see a
  missing gap; only the measured boxes do.
- `chart_tick_budget` / `assert_chart_ticks` / `chart_dataset_cues` —
  live Chart.js v4 config reads via `Chart.getChart(canvas)`
  (`maxTicksLimit` / `autoSkip` / `maxRotation`, per-dataset
  `borderDash` / `pointStyle` / `fill`). **Deliberately config-read
  altitude**: the authored config is the design contract; rendered
  label-collision pixel measurement flakes and is out of scope.

Plus the **viewport × theme matrix**: `MATRIX` (320 / 390 / 430 /
772 px × light / dark), `matrix_id`, and
`apply_matrix_leg(page, width, theme, set_theme=...)`. The default
theme application stamps `document.documentElement.dataset.theme`
*and* emulates `prefers-color-scheme`; an app whose theme boot reads
its own persisted state (e.g. its own localStorage key)
passes its own `set_theme` callable. Call it **after** navigation, and
pair it with a boot-check that the theme actually took (assert a
token-driven computed style flipped) — the same fail-loud idiom as the
nav harness's coarse-pointer assert.

**Consumption is vendor-verbatim**, like `app/tray/single_instance.py`:
copy the file byte-identical into the app's `tests/e2e/`; every
selector, budget, and theme mechanism is a call-site argument, so the
copy never forks (it imports only the stdlib and
`playwright.sync_api`). It is catalogued in `.fleet.toml`'s
`[components]` table, so it stays mypy-strict-gated here and ships
clean.

The helper is proven by its own suite
(`tests/e2e/test_geometry_helper.py`) against hermetic twin fixture
pages (`tests/e2e/fixtures/geometry/`): every check passes on
`compliant.html` and fails on `violating.html` at all eight matrix
legs, on both engines. The fixtures bundle a test-only copy of
Chart.js v4 (never served to any app; `_vendored/` remains the only
shipping channel). Two-engine run:

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/e2e/test_geometry_helper.py --browser chromium --browser webkit
```

(One-time prereq beyond the README's Chromium install:
`playwright install webkit`.)

Altitude split: `~/.claude/design.md` owns the
normative contract, `design_lint.py` proves the static half,
`/design-sync` reports the rendered leg as **unmeasured** for a repo
that lacks this harness — this helper is what turns that leg
measurable. Migrating one app's original inline assertions to
the helper is the reference adoption.

### Design surface capture

`tests/e2e/_surface.py` is the
vendored hook that turns an app's e2e suite into a **design inventory**.
The `/design-review` walk opens only primary tabs, the Settings gear and
declared extra steps; the suite already opens the sheets, dialogs, menus
and error states to test them. A test calls the hook once its surface is
open, so adding a surface to the design inventory is the same act as
testing it, with no second declaration anywhere:

```python
from tests.e2e._surface import surface

def test_sort_sheet(page):
    ...open the sheet...
    surface(page, "jobs.sort-sheet")
```

- **Naming.** Lowercase, dot- or hyphen-separated (`jobs.sort-sheet`),
  unique per app. Anything else raises `ValueError` in capture mode. The
  first call for a name wins; later calls with it are skipped.
- **Takes a bare Playwright `Page`**, so it fits `pytest-playwright`'s
  `page`, a wrapper such as `authed_page`, and pages built by hand from
  `browser.new_context(...)` or `sync_playwright`.
- **The no-op guarantee.** With `DESIGN_SURFACE_CAPTURE` unset (or empty)
  `surface()` returns after one environment lookup: it does not touch the
  page, the disk, or even look at the name. The normal gate pays nothing.
- **Capture mode.** `DESIGN_SURFACE_CAPTURE=<dir>` points at a directory
  `/design-review` prepared: `script.js` (the in-page measurement),
  `params.json` (its argument) and an optional `capture.json`
  (`{"theme_storage_key": "<localStorage key>"}`). For `light` then `dark`
  the hook flips the theme **in place**, so the surface stays open and the
  test is not re-run: it emulates the colour scheme, waits two animation
  frames, screenshots the viewport to `<name>.<theme>.png` and writes
  `<name>.<theme>.json`, then restores the page's original scheme. With a
  `theme_storage_key` it also sets that key and the `data-theme` attribute
  (and restores them), for apps whose theme is an explicit toggle. Each
  JSON records the context (`engine`, `viewport`, `phone` by user agent),
  what the page then reported as its theme (`observed`, so a flip the app
  overwrote is visible), and the script's `metrics`. A script that throws is
  written as `{"error": ..., "metrics": null}`, never as an empty success.
  The JSON is byte-stable: sorted keys, no timestamps. Nothing is ever
  written outside the capture directory.
- **Collection.** Import the filter into the conftest with one line,
  `from tests.e2e._surface import pytest_collection_modifyitems  # noqa: F401`.
  While the env var is set it deselects every test that never reaches
  `surface(`, so a capture run executes only the tests that capture. A test
  reaches it by a direct call in its body or through a helper it names: the
  hook follows every name in the test's source, called or passed on as an
  argument (a flow runner's `run_flow(page, step_one, (step_two, opts))`),
  into functions and methods defined in the repo (module-level names,
  imported helpers, `self.` methods; four levels deep, never into the stdlib or site-packages). A test whose
  source, or a helper's, cannot be read is kept. One log line per run counts
  the tests kept by direct call, kept through a helper, kept because
  unreadable, and deselected; a run that keeps nothing logs a warning.
- **Never against a live app.** Capture a suite that boots its own
  disposable server and throwaway data (the live-instance guard above
  applies unchanged); never one pointed at the app you use. One process at
  a time per capture directory. Screenshots and inventories stay local and
  are never attached to GitHub.

Vendor-verbatim like the other e2e primitives: copy the file byte-identical
into the app's `tests/e2e/` and record it in the app's `.fleet.toml`
`[vendored]` table (manifest key `surface_capture`); it imports only the
stdlib, `pytest` and `playwright.sync_api`, and nothing from fleet-config,
which supplies the script as a file. It is proven by
`tests/e2e/_surface_hook_checks.py` (cases of `test_harness_helpers.py`) against a static fixture page
(`tests/e2e/fixtures/surface/`), including the unset no-op, both themes,
restore, first-call-wins, name validation and the collection filter.

### Screenshot baseline

A move-only refactor (a stylesheet split, a markup move, a script broken
into modules) should not change a single pixel, and the agent that ships it
proves that from the gate rather than asking anyone to look at a phone. Two
vendored files do it:

- `tests/e2e/_shot.py` (manifest key `shot_capture`) captures.
  `capture_screen(browser, url, "home", SHOTS_DIR)` writes
  `home-phone-light.png`, `home-phone-dark.png`, `home-desktop-light.png`
  and `home-desktop-dark.png`: phone (390x844 at device scale 3, touch) and
  desktop (1280x900), light and dark, by default. Each variant gets its own
  context with the page's `Date` frozen at one fixed instant (timers still
  run), a fixed time zone and locale, and the colour scheme emulated; an
  app whose theme is an explicit toggle sets it in `prepare(page, variant)`.
  `shot()` waits for the network, fonts, images, every finite animation and
  three still frames before it captures, and refuses a page whose clock is
  not pinned or whose text shows this machine's home folder or the synthetic
  account name (see "Synthetic host identity" above). A screen that
  needs driving first opens `variant_page(browser, variant)` and calls
  `shot()` itself. Add `CHROMIUM_CAPTURE_ARGS` to the suite's
  `browser_type_launch_args` (this repo's `tests/e2e/conftest.py` shows
  how): with partial raster on, one DOM can paint two sets of pixels.
- `scripts/shot_baseline.py` (manifest key `shot_baseline`) compares, with
  its config in the adopter's `.fleet.toml` `[shot_baseline]` table
  (`enabled`, `shots_dir`, `capture`, the four band limits and an
  `allowed_to_differ` table of file name to reason). The script's docstring
  lists every key and default.

**The contract.**

- The baseline PNGs under `shots_dir` are committed. The comparison is
  against the git index, which is `HEAD` in a clean tree and lets a staged
  re-baseline be what is compared.
- `--check-tree --since <epoch>` compares every committed shot written at or
  after the instant the capture started; one written earlier was not
  recaptured (a routed slice that did not reach it) and is counted, never
  passed as identical. `--baseline` runs the configured `capture` command
  first. With no mode flag the capture runs twice and the runs are compared
  with each other, which proves the capture itself is reproducible.
- A verification run never leaves rewritten PNGs behind: every mode restores
  the shots it rewrote from the index. A modified shot that the run did not
  rewrite (an unstaged re-baseline from before it) is left alone.
- A shot passes when it is byte-identical, or differs only as the
  rasteriser differs from itself: at most 500 pixels off by at most 2/255,
  or at most 64 pixels off by at most 24/255 (one antialiased glyph edge at
  device scale 3). Real UI movement is hundreds of levels on whole glyphs
  and edges. Every pass inside a band is listed by name.
- Exit 0 is no visible change; 1 is drift; 2 is bad configuration; 3 is
  NOT CONFIRMED: git unusable, Pillow missing, no committed baseline, no
  shot recaptured, an unreadable image, or the capture command failed. The
  gate fails on 3; it is never a pass.

**In the gate.** `scripts/verify-before-ship.ps1` records the time before
its e2e stage. When the routed slice ran the capture it runs
`--check-tree --since <that time>`, otherwise `--baseline`; when routing
skipped the browser suite it prints that the baseline was skipped too.

**A drift has two causes, never a third.** Either the UI changed on purpose
and the baseline owes a re-baseline, or something on screen is unpinned (a
clock, a path, an animation still in flight), and the fix belongs in the
capture. Widening a band or allowlisting a shot to get green is the one
move that makes the gate worthless; `allowed_to_differ` is only for content
that genuinely cannot be pinned, with the reason written next to it.

**Re-baselining a deliberate UI change, in the same PR:**

1. Run the capture (`python -m pytest <the capture target>`); it rewrites
   the PNGs under `shots_dir`.
2. Look at what moved (`git diff --stat -- <shots_dir>`, then open the
   files) and confirm only the intended screens changed.
3. `git add <shots_dir>` and commit the PNGs with the change. Review sees
   the image diff; the gate now compares against the staged copy.

**The refactor-lane rule.** A move-only PR changes no shot. Its PR body
quotes the gate's final line, `shot baseline: PASS -- N of N committed
shot(s) recaptured, 0 drifted`, and touches nothing under `shots_dir`.

**Limits.** The baseline belongs to the machine that captured it: fonts and
the rasteriser differ between hosts, so the comparison runs in the local
gate, not on a CI runner with a different image. Behaviour a desktop
browser engine cannot reproduce (an installed home-screen PWA's repaint,
the microphone, the on-screen keyboard) still needs a device check. Commit
only screens rendered from fixture data: the baseline is public wherever
the repo is.

**Adopting.** Copy both files byte-identical and record them in the app's
`[vendored]` table; add `[shot_baseline]` with `enabled = true` and a
`capture` argv that runs only the capture tests; write one test that calls
`capture_screen` per screen; run it, review the PNGs, commit them; add the
gate stage. Proven here by `tests/unit/tools/test_shot_baseline.py` (the bands, every
exit state, restore, the capture modes) and `tests/e2e/test_shot_capture.py`
on the component gallery: two captures of the same commit compare clean, and
a deliberate one-rule change fails and is restored.

### Layout lint

Behaviour tests prove a sheet opens; they do not prove it fits the phone.
A reason line overflowing a phone bottom sheet shipped that way: every e2e
test passed because they assert behaviour, and the visual leg was an agent
looking at the default views, not the state the change created.
`tests/e2e/_layout_lint.py` (manifest key `layout_lint`) measures layout in
the page for exactly the states a change creates, so the proof is
deterministic and lives in the test.

```python
from tests.e2e._layout_lint import capture_states

def test_reason_sheet_layout(browser, app_url):
    def reason_sheet(page):
        page.goto(f"{app_url}/jobs")
        page.get_by_role("button", name="Why?").click()

    capture_states(browser, {"jobs.reason-sheet": reason_sheet})
```

A *state* is a named setup function the test already has: navigate, open
the sheet, stub the data. `capture_states` runs each one on a fresh pinned
page (`_shot.variant_page`) at phone (390x844, scale 3, touch) and desktop
(1280x900), light and dark; settles and screenshots it with `_shot.shot`;
lints it; writes `manifest.json`; and fails the test on any error finding.
`lint_layout(page)` and `assert_layout_clean(page)` lint a page a test is
already driving, without capturing.

**What fails** (`Finding.kind`, every one an error):

| kind | what is measured |
|---|---|
| `page-overflow` | the document is wider than the viewport, scrollable or hidden behind a root `overflow-x: hidden` |
| `overflow` | an element's content range runs past its own box and the element does not scroll by design (`overflow-x: auto \| scroll`); only the innermost spilling element is named |
| `clipped` | an ellipsis, a hidden overflow or a line clamp cuts text and nothing offers the full text (`title` on it or an ancestor, or `aria-label`) |
| `overlap` | two interactive elements' boxes intersect by more than 1px |
| `offscreen` | an interactive element no scroll can bring into view: partly outside the viewport horizontally (outside a horizontal scroller), outside it vertically in a fixed or sticky layer with no vertical scroller between it and the layer, or cut off by an ancestor that clips without scrolling (`overflow: hidden \| clip`) |
| `tap-target` | on a phone, an interactive element's effective box (visual box plus `::before`/`::after` hit-area expansion, `_geometry.EFFECTIVE_RECT_JS`) is under 44x44px |

`contrast` (text under WCAG AA, 4.5:1 or 3:1 for large text, against its
composited background) is a **warning**: in the manifest, never a failure,
and text over a background image is not measured.

What the lint deliberately does not count: an element `checkVisibility()`
reports as not rendered (the content of a closed `<details>` still has
layout boxes and a visible computed style); a hit-area `::before` or an
absolutely positioned or fixed descendant, such as an avatar's corner
badge, that reaches past its box (the in-flow content, not `scrollWidth`,
decides `overflow`); a 1px screen-reader-only box; nested controls; a control
scrolling beneath a fixed or sticky layer (the floating nav pill); a
focusable region that wraps controls (a scroll pane, Streamlit's main
section); an element inside a horizontal scroller; a control below the fold of a page
or of a fixed layer that scrolls vertically (a long Settings dialog), since a
scroll reaches it; an absolutely positioned control whose containing block lies
outside the `overflow: hidden` box it is nested in; an inline link inside
running text (WCAG 2.5.8); form controls' own internal scrolling.

**Allowing a finding.** `allow={css selector: reason}` per call. An
allowed finding stays in the manifest with its reason and stops failing.
An empty reason or a selector the page cannot parse raises `ValueError`.
Allow framework chrome the app cannot restyle (Streamlit's header buttons),
never the app's own defect: the allowlist is reviewed like a baseline.

**Screenshots never enter the tree.** The proof folder is `UI_PROOF_DIR`
if set, else `<temp>/ui-proof`; one inside any git work tree raises
`ValueError`. Screenshots stay local and never go to GitHub. A PR may
quote `Manifest.summary()` and `Finding.line()`: counts per leg, the kind,
an element path and the measurement, never the page's text.

**The manifest.** `manifest.json` holds every state x viewport x theme:
its screenshot path, its milliseconds, and its findings with kind,
severity, element, the other element of an overlap, the measurement, the
first 40 characters of the element's text (local only) and any allow
reason. A second call merges into it by state x viewport x theme. A
manifest that cannot be read fails that call and is left untouched, so
earlier legs are never replaced by a failed read.

**Apps with a theme toggle** pass `theme_storage_key=<localStorage key>`:
the theme is written there and to `data-theme` before any page script
runs. Apps that follow `prefers-color-scheme` need nothing.

**Streamlit.** The same helper, against the suite's disposable
`streamlit run` on its e2e port; a state navigates by URL or drives
widgets, then waits for its content. `tests/e2e/test_harness_helpers.py`'s
Streamlit node lints this scaffold's Welcome view, allowing only
Streamlit's own chrome by its `data-testid` hooks.

**Cost**, measured on this host (Chromium, headless): the lint itself is
about 12 ms on a 962-element page. A leg is one fresh context, the state's
setup, settle and screenshot: about 0.7 to 0.9 s for a static page and
about 1.4 s for a Streamlit view. One state over the default four legs is
about 3 s static, about 5.5 s Streamlit. Cap the cost with
`viewports=`/`themes=` only where a state truly cannot differ, and lint
only the states a change creates.

**Proven here** by `tests/e2e/test_harness_helpers.py` against
`tests/e2e/fixtures/layout/sheet.html`: loaded bare it carries a reason
line in a `white-space: nowrap` span overflowing a phone sheet, an
ellipsized chip label with no title, and a button laid over another, and
fails with exactly those three findings by name (the sheet line fits at
desktop width, so desktop names two); `?fixed=1` repairs each and passes.
`fixtures/layout/intended.html` holds the layouts that are not defects, a
closed disclosure and a corner badge: it lints clean, and `?open=1` brings
back the disclosure's own findings.

**Adopting.** Copy `_layout_lint.py` byte-identical beside `_geometry.py`
and `_shot.py` (it imports both from `tests.e2e`) and record all three in
the app's `[vendored]` table. Write one `capture_states` call per change
that creates a state, run it, read the manifest, fix or allow with a
reason.

---

## Cost economics

### Loop 1 (agent, headed)

A typical verification cycle on a Streamlit tab:

| Step                | Approx tokens         |
| ------------------- | --------------------- |
| `browser_navigate`  | ~300 in / 100 out     |
| `browser_snapshot`  | ~1 000–2 000 in       |
| `browser_click`     | ~200 in / 100 out     |
| Agent reasoning     | ~1 000–3 000 in/out   |
| **Total / cycle**   | **~5 000–10 000 in**  |

At current rates:

| Model       | Per cycle    | A 10-cycle dev session |
| ----------- | ------------ | ---------------------- |
| Sonnet 4.6  | ~$0.02–0.05  | ~$0.20–0.50            |
| Opus 4.7    | ~$0.10–0.25  | ~$1–2.50               |

A *failed* cycle that triggers a screenshot adds ~$0.05–0.20 in vision
tokens. Worth it on failure (the picture diagnoses the problem); not
worth it as a default.

### Loop 2 (regression, headless)

**$0 per run.** No model in the loop. Cost is wall-clock: ~2–5 s per
test on a warm boot, ~10 s for the cold boot. A 10-test suite runs in
under a minute. Free to run on every push.

### The expensive failure mode

The thing that actually wastes money is an agent that **loops** because
the page state confused it (Streamlit rerun timing, websocket reconnect,
modal it didn't expect). Mitigation:

- Cap actions per cycle in the prompt.
- Tell the agent: "if state is unexpected, stop and ask, do not
  guess." This is cheaper than 30 speculative tool calls.

---

## Best practices, in priority order

1. **Stable `key=` on every widget you'll assert against.** Rename =
   breaking change.
2. **Test behaviors, not rendering.** "Upload + Classify produces
   non-empty table" = behavior. "Button exists" = noise.
3. **Boot once, navigate often.** Restart only when the app's startup
   code changed.
4. **a11y snapshot beats screenshot, almost always.**
5. **Cap iterations.** ≤ 5 actions per verification cycle.
6. **Don't write `tests/e2e/` for verification.** Throwaway is the
   default; permanence is the exception.
7. **Pin Playwright + browser version** if you commit a regression
   suite. `requirements.txt` plus `playwright install chromium` in the
   bootstrap.
8. **Trim aggressively.** A growing e2e suite that nobody trims is
   the actual bloat. Delete the test when you delete the feature.

---

## Bootstrap on a fresh PC

When I clone this scaffold onto a new machine:

1. **Install Node** (for `npx`). Already needed for many other dev
   tools.
2. **Install Claude Code** (and/or Codex CLI). Already part of my
   stack.
3. From the project root, add the Playwright MCP server:
   ```powershell
   claude mcp add --scope project playwright -- npx -y "@playwright/mcp@latest" --headed
   ```
4. First time the MCP fires, let `npx` download the package and
   `playwright install chromium` install the browser. ~150 MB, one-time.
5. Boot the app:
   ```powershell
   .\launch_app.bat
   ```
6. Ask the agent to verify a known behavior. If a Chromium window pops
   up and the agent reports back, the loop is wired.

That's it. There's no per-project Playwright config, no test runner to
configure, no CI integration. The whole point is that the verification
loop is *zero-config infrastructure that lives outside the repo*.

---

## Troubleshooting

| Symptom                                             | Likely cause / fix                                                                                |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Chromium window doesn't appear                      | MCP launched headless. Check `--headed` is in the `claude mcp add` command. `claude mcp list` to inspect. |
| `npx` hangs on first run                            | First-time package download. Wait once; cached afterward.                                          |
| Agent can't find a widget                           | Missing or unstable `key=`. Add one. Then rerun.                                                   |
| Streamlit tab shows blank in the browser            | Streamlit didn't finish reruning. Tell the agent to `wait_for` a known element before snapshotting.|
| Same test passes locally, fails in CI               | CI is headless, local is headed. Some Streamlit components render slightly differently. Use `wait_for_selector` aggressively. |
| Agent loops forever                                  | No action cap in the prompt. Always include "≤ N actions, then report."                           |
| Screenshot is huge in tokens                         | Vision tokens are expensive. Snapshot instead. Screenshot only on failure.                         |
| WebKit full-suite run: verbose log shows every test PASSED, then no summary line ever prints (0% CPU, hung indefinitely) | Stale `WebKitNetworkProcess.exe` zombies from a previously-killed run wedge the Node driver's exit-time cleanup, blocking `browser.close()`/`playwright.stop()` forever. Check with `Get-CimInstance Win32_Process -Filter "Name='WebKitNetworkProcess.exe'"` — `taskkill /F` reports "no running instance" for these because they're already-dead, handle-held zombies (only a reboot, or the exit of whatever holds the handle, clears them). Mitigation: a bounded-teardown `conftest.py` fixture override (see "Bounded WebKit driver teardown" below) force-kills the driver process on timeout so pytest always reaches its summary. |

---

## Why this lives in the scaffold (not in each project)

Browser testing is **infrastructure that should be the same across all
my projects**. Per-project variation = drift = "wait, how did I set this
up last time?" The scaffold's CLAUDE.md mirrors the testing rules into
every clone, and this doc is the single canonical explanation. When I
update the recipe, I update it here.

The corresponding rules in `docs/agents/CLAUDE.master.md` (the **End-to-end
UI testing** section) are the *enforcement* layer: they tell every AI
agent that drops into a downstream repo what to do and what not to do.
This doc is the *teaching* layer: it tells *me* why those rules exist.

## End-to-end UI testing

Moved verbatim from `CLAUDE.md` so the always-on file stays under its size cap. `CLAUDE.md` keeps each section's heading, its *apply only if* gate and one-line rules, and points here for the full procedure, reasoning, snippets and decision records. Headings match `CLAUDE.md`'s, so a reference to a section by name resolves in either file.

*Apply only if this project serves a browser UI (Streamlit, FastAPI, Flask, etc.).*

Two loops, kept separate.

### Iterative verification (headed, agent-driven)
- Drive the running app via **Playwright MCP server in `--headed` mode** (Claude Code, Codex CLI); no MCP support → small `playwright` Python script via Bash, `headless=False`.
- Boot the app **once** on a fixed port (Streamlit default 8501), leave it running. Don't restart between iterations unless `set_page_config` or top-level imports changed.
- Prefer a11y `snapshot` over `screenshot` (DOM cheaper than pixels in tokens). Screenshot only on failure or final visual confirmation.
- Cap ≤5 actions per cycle, then report. Stop and ask if page state is unexpected — don't loop blindly.
- Target widgets via stable `key=` using `page.get_by_role(..., name=...)` or `page.get_by_test_id(...)`.
- Do NOT create files under `tests/e2e/` for verification — throwaway, conversation-only. Promotion to a permanent test is a separate, deliberate decision.

### Regression suite (headless, pytest-playwright)
Optional, lives at `tests/e2e/`. Don't create the folder until the first regression test is actually justified.

- Add a test only when all three hold: (1) silent breakage would hurt, (2) can't be caught by a unit test under `tests/`, (3) behavior has stabilized.
- Run via `& .\.venv\Scripts\python.exe -m pytest tests/e2e/` (Windows) / `./.venv/bin/python -m pytest tests/e2e/` (POSIX). No LLM in the loop, zero per-run cost.
- One shared session fixture boots the app plus any service dependencies (API process, worker, PTY host, …) once per pytest run. Engine-agnostic: `streamlit run`, `uvicorn`, `flask run` are all just the launch command.
- Default to isolation: boot a disposable instance; if target port occupied with no opt-in, **refuse** (`pytest.exit`, naming the flag) rather than killing/reusing what's there. Bare `pytest tests/e2e` must never silently drive a live app the harness didn't start.
- Opt-in to *acting on* an occupied port = one loudly-named env var per project (`<APP>_E2E_LIVE`; scaffold's `STREAMLIT_E2E_LIVE`) — never an opt-**out** flag (e.g. `E2E_FORCE_AUTOBOOT=1` has backwards polarity: forgetting to set it silently re-enables adoption).
- What the flag permits differs per repo — don't conflate: one app's `<APP>_E2E_LIVE` = read-only assertions against the live tray, never a kill (`_require_live_tray` guard; `--e2e-autoboot` never adopts the live session-host on `:8446`, always spawns its own on a free port). This scaffold's `STREAMLIT_E2E_LIVE` = kill-and-restart via `ensure_fresh_streamlit`, legitimate only because the target is a stateless, cheap-to-restart dev server *and* goes through this repo's own canonical restart helper, never a by-hand kill. A repo adopting the vendored guard picks its own meaning, documented in the guard's exit message pointing at that repo's CLAUDE.md. **Log** which instance (disposable vs acted-on-live) the suite is driving and why, so a hung run is diagnosable from its own output.
- Isolate anything stateful — never adopt-and-mutate a host holding the user's live work, even under the live opt-in. The reclaim-on-opt-in rule is safe only for a stateless, cheap-to-restart webapp. A host owning user state or child processes (session-host, worker with in-flight jobs, PTY host) must **always** get the harness's own disposable instance on a free port, injected via env override — never the live fixed port, opt-in or not. Litmus test: is the thing I'd be touching holding work the user would be upset to lose? If yes, isolate unconditionally. Same bar — a destructive test scopes to what it created: snapshot pre-existing ids before acting, kill only the delta, never `.first`/"whatever's in the list".
- Is a `/propagate-vendored` component: `tests/e2e/_e2e_live_guard.py` (manifest key `e2e_live_guard`). The policy — check target port, refuse (`pytest.exit`, naming the flag) if occupied with no opt-in, else log the decision — is shape-independent; only the port number, flag name, and how the disposable instance boots are call-site parameters. Same vendoring pattern as `app/tray/single_instance.py` and `tests/e2e/_geometry.py`: copy the file byte-identical into an app's `tests/e2e/`, call `require_disposable_instance(port, flag_env_name)` from the fixture, let `/propagate-vendored e2e_live_guard` hash-verify and re-vendor fleet-wide. Adopter records the entry in its own `.fleet.toml`'s `[vendored]` table — never here.
- Boot the app with `synthetic_host_env()` and read host identity in tests only through the `synthetic_host` fixture (vendored `tests/host/_synthetic_host.py`); the conventions ratchet's `host-identity` rule flags direct reads.
- Boot failure is a hard failure — never `pytest.skip`. A suite that skips when the app isn't up reports green on a build it never tested. Skip is fine for the ad-hoc "use whatever tray I have running" path; the pre-ship path must fail loud.
- Keep the suite small — target < 15 tests total. Tempted to add a 20th → delete two first.
- No Page Object Model. Too much ceremony for this size.
- Don't gate commits on e2e. Run on push or in CI, not in pre-commit.
- When you remove a feature, remove its e2e test in the same commit.

### Mobile / phone-first UI testing
*Apply only if the app's primary surface is a phone.*

- Project the regression suite onto **WebKit** with a device-emulation descriptor (Playwright ships iPhone/Android descriptors — viewport, user-agent, touch, scale factor). WebKit shares the iOS Safari rendering + JS engine, reproducing most "Safari is unhappy" bugs on Windows/Linux before a real phone.
- Run it only where the engine or the viewport changes the outcome (see "Mobile projection" above): layout and geometry, touch targets, the nav, the composer and keyboard input, safe-area. Functional tests (routes, polling, payloads, menus, readbacks, dialogs with no geometry and no engine branch) run on **one** engine. Pin qualifying tests with a fixture or marker (such as `chromium_projection_only`) and keep the projection always-on *there* — never make it opt-in for the whole suite, and never run it on everything.
- WebKit-on-Windows is *not* real iOS: no iOS shell, no real WKWebView memory limits, no Apple keyboard, no Add-to-Home-Screen container. For residual shell-only bugs, attach PC DevTools to a real phone via `ios-webkit-debug-proxy` (bridges the iOS Web Inspector to a local port Edge/Chrome DevTools can attach to). Playwright cannot drive real iOS Safari — only its bundled WebKit and the iOS Simulator on macOS.
