"""Session fixtures for the headless e2e regression suite.

`streamlit_app` defaults to a **disposable** instance: if the e2e port is
free it boots a fresh Streamlit against the current code on disk (see
`tests/_streamlit_lifecycle.py`); if the port is already occupied it
*refuses* rather than silently killing or adopting whatever's there — a bare
`pytest tests/e2e` must never touch a process it didn't start. Set
`STREAMLIT_E2E_LIVE=1` to explicitly permit reclaiming (kill + fresh
restart) an occupied port. The check-refuse-log policy itself is the
vendor-verbatim `_e2e_live_guard.py` (issue #191/#194); this fixture owns
only the Streamlit-specific boot/teardown around it. See `CLAUDE.md` ("End-to-
end UI testing" — live-app isolation); reference implementation: an
adopter's `<APP>_E2E_LIVE` in its `tests/e2e/conftest.py`.

`static_server` serves `app/webapp/static` over HTTP for the
vendored-component harnesses (their ESM imports don't run from `file://`).
`pytest-playwright` supplies the `page` fixture.

`_static_gets_from_disk` makes every browser context answer the static servers' GETs from disk
(`_loopback.py`) so a run opens almost no sockets to them: every closed one
parks a loopback port in TIME_WAIT, and a drained pool surfaces as
`net::ERR_ADDRESS_IN_USE`, which the same module reports as "PORT POOL
EXHAUSTED" instead of a page failure.

`playwright` overrides pytest-playwright's own session fixture for one reason:
to start the Node driver from a neutral working directory, so nothing it
spawns can pin this checkout (`_neutral_driver_cwd`, #236).

`pytest_sessionfinish` runs the leaked-browser-helper sweep
(`_browser_sweep.py`, #203) once the whole session — fixtures included — is
torn down, so a run that left a WebKit helper behind cleans up after itself
instead of accumulating orphans that later block `git worktree remove`.

The webapp uses no TLS locally, so no `browser_context_args` override is
needed — unlike a self-signed-cert project, which would add
`ignore_https_errors` here.
"""

from __future__ import annotations

import os
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, Playwright, sync_playwright

from tests._streamlit_lifecycle import (
    STREAMLIT_E2E_PORT,
    ensure_fresh_streamlit,
    kill_streamlit_on_port,
)
from tests.e2e._browser_sweep import sweep_browser_helpers
from tests.e2e._e2e_live_guard import require_disposable_instance
from tests.e2e._loopback import (  # noqa: F401 — port-pool report hooks
    pytest_runtest_makereport,
    pytest_terminal_summary,
    routing_every_context,
    serving,
)
from tests.e2e._shot import CHROMIUM_CAPTURE_ARGS
from tests.e2e._surface import pytest_collection_modifyitems  # noqa: F401 — capture-mode deselect (#408)

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "app" / "webapp" / "static"

# Explicit bounded default for Playwright action + navigation waits (#61).
# Playwright's implicit 30 s stacks into opaque multi-minute hangs under
# pytest-timeout; 15 s fails fast with a TimeoutError that names the locator.
# Widen for slow CI runners via E2E_DEFAULT_TIMEOUT_MS without a code change.
_DEFAULT_TIMEOUT_MS = int(os.environ.get("E2E_DEFAULT_TIMEOUT_MS", "15000"))

# Opt-in to reclaiming an already-occupied e2e port (#191). Loudly named and
# opt-IN on purpose — the inverted opt-OUT shape (forgetting a flag silently
# adopts a live app) is exactly the footgun this convention exists to avoid.
_E2E_LIVE_ENV = "STREAMLIT_E2E_LIVE"


class _QuietHandler(SimpleHTTPRequestHandler):
    # HTTP/1.1 keeps the connection open between requests. The stdlib default
    # (HTTP/1.0) closes it after every response, so one gallery load opened ~43
    # sockets; each closed one parks a loopback ephemeral port in TIME_WAIT for
    # minutes, and a full run drained the pool (`net::ERR_ADDRESS_IN_USE`).
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:  # noqa: D102 — silence per-request stderr noise
        pass


@pytest.fixture(scope="session")
def streamlit_app() -> Iterator[str]:
    """Boot a disposable Streamlit for the whole pytest session; kill it after.

    Refuses (does not kill or adopt) an occupied e2e port unless
    `STREAMLIT_E2E_LIVE=1` explicitly opts in to reclaiming it (#191/#194).
    """
    require_disposable_instance(STREAMLIT_E2E_PORT, _E2E_LIVE_ENV)
    base_url = ensure_fresh_streamlit(STREAMLIT_E2E_PORT)
    try:
        yield base_url
    finally:
        kill_streamlit_on_port(STREAMLIT_E2E_PORT)


@contextmanager
def _neutral_driver_cwd() -> Iterator[str]:
    """Run the enclosed block with this process's cwd outside the checkout (#236).

    Everything Playwright spawns inherits a working directory: the Node driver
    takes this process's (`playwright/_impl/_transport.py` passes no `cwd`),
    each browser takes the driver's, and each helper — `WebKitWebProcess`,
    `WebKitGPUProcess`, `WebKitNetworkProcess` — takes the browser's. Run the
    suite from `<repo>-wt-<N>` and that whole tree roots itself in the
    worktree, and **Windows will not delete a directory that is a live
    process's cwd**.

    That would be self-clearing if the helpers ever exited. They do not always:
    a helper killed with its browser (a teardown watchdog's `taskkill /F /T`,
    a hard host kill) can wedge *inside* termination — `ExitStatus` set, so
    `taskkill` answers "no running instance", yet a thread still alive and the
    cwd handle still held. Nothing can reap it, so the directory it pins is
    pinned for good; six empty, undeletable worktrees accumulated on the fleet
    host that way.

    So don't fight the wedge — make it harmless. With the driver started from
    `%TEMP%` no helper ever roots in the checkout, and a wedged one pins a
    directory nobody wants to delete. `gettempdir()` deliberately, **not**
    `mkdtemp()`: a per-run temp directory would become unremovable by the exact
    mechanism this exists to avoid.

    Only the driver's *spawn* needs the neutral cwd — the driver's own working
    directory is fixed at spawn and is what every later `launch()` inherits —
    so this restores the caller's cwd immediately and pytest carries on from
    the checkout as before. `tests/e2e/_cwd_isolation_checks.py` pins it.
    """
    original = os.getcwd()
    neutral = tempfile.gettempdir()
    os.chdir(neutral)
    try:
        yield neutral
    finally:
        os.chdir(original)


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    """pytest-playwright's session driver, started from a neutral cwd (#236).

    Same fixture name as pytest-playwright's own, so the override is picked up
    automatically without changing a single test. The *only* difference is
    `_neutral_driver_cwd` around the spawn: this repo's e2e suite regularly
    runs from a linked worktree, and a driver started there roots every browser
    and helper it spawns in a directory the run is expected to delete afterwards.
    """
    with _neutral_driver_cwd():
        pw = sync_playwright().start()
    try:
        yield pw
    finally:
        pw.stop()


@contextmanager
def serve_directory(directory: Path) -> Iterator[str]:
    """Serve *directory* over loopback HTTP on an ephemeral port.

    Shared by `static_server` and any test module that needs its own tree
    served (e.g. the geometry-helper fixtures under `tests/e2e/fixtures/`).
    """
    handler = partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Declared so every browser context answers this server's static GETs
        # from disk instead of opening sockets to it (`_loopback.py`).
        with serving(server.server_address[1], directory):
            yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture(scope="session")
def static_server() -> Iterator[str]:
    """Serve app/webapp/static over HTTP on an ephemeral port for the session."""
    with serve_directory(STATIC_DIR) as base_url:
        yield base_url


# Does the element own the first and last pixel rows of its 44px target, and a
# point just outside its left and right edges? Whole pixels: Chromium rounds a
# half-pixel hit test into the neighbouring target.
HIT_EDGES_JS = """el => {
  el.scrollIntoView({ block: 'center' });
  const b = el.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
  const out = (44 - b.height) / 2;
  return [[x, b.top - out], [x, b.bottom + out - 1], [b.left - 1, y], [b.right + 1, y]]
    .map(([px, py]) => document.elementFromPoint(px, py) === el);
}"""


def load_gallery(page: Page, base_url: str) -> Page:
    """Load the demo gallery into *page* and wait until its module script is ready."""
    page.goto(f"{base_url}/_vendored/demo/demo.html")
    page.wait_for_selector("body[data-demo-ready='1']")
    return page


@pytest.fixture(scope="session", autouse=True)
def _static_gets_from_disk() -> Iterator[None]:
    """Every browser context this session creates answers declared servers' static GETs from disk."""
    with routing_every_context():
        yield


@pytest.fixture()
def gallery(static_server: str, page: Page) -> Page:
    """The demo gallery, loaded and module-script-ready, in the light theme."""
    return load_gallery(page, static_server)


@pytest.fixture()
def new_page(browser: Browser, browser_context_args: dict) -> Callable[..., AbstractContextManager[Page]]:
    """Open a page in its own fresh browser context, as the `page` fixture would.

    One e2e test runs several isolated cases (`_cases.py`); each case opens its
    own page here so nothing a case does (theme, storage, routes, init scripts,
    a fake clock) leaks into the next. Keyword arguments override the context
    arguments, e.g. `new_page(viewport={...})`.
    """

    @contextmanager
    def _open(**overrides: object) -> Iterator[Page]:
        context = browser.new_context(**{**browser_context_args, **overrides})
        try:
            fresh = context.new_page()
            fresh.set_default_timeout(_DEFAULT_TIMEOUT_MS)
            fresh.set_default_navigation_timeout(_DEFAULT_TIMEOUT_MS)
            yield fresh
        finally:
            context.close()

    return _open


@pytest.fixture()
def new_gallery(
    new_page: Callable[..., AbstractContextManager[Page]], static_server: str
) -> Callable[[], AbstractContextManager[Page]]:
    """Open the demo gallery in a fresh browser context, once per case."""

    @contextmanager
    def _open() -> Iterator[Page]:
        with new_page() as fresh:
            yield load_gallery(fresh, static_server)

    return _open


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Sweep browser helpers this run orphaned inside *this* checkout (#203).

    A session hook, not a fixture finalizer: it must run after *every* fixture
    — including pytest-playwright's own session-scoped `browser` — has already
    torn down, or the sweep would be looking at a browser that is still
    legitimately running. Advisory by design: it reports and never changes
    `exitstatus`, because neither an unkillable already-exited zombie nor a
    helper wedged inside termination is a test failure (see `_browser_sweep`
    for why both exist).

    A wedge rooted in *this* checkout is still printed by name: it is the one
    residue nothing can reap, so `git worktree remove` will fail as "busy"
    afterwards and the reader needs to know why (#236). `_neutral_driver_cwd`
    above is what stops this run from creating one.
    """
    result = sweep_browser_helpers(REPO_ROOT)
    print(f"\n{result.summary()}")
    for entry in result.killed:
        print(f"  reclaimed leaked helper: {entry}")
    for entry in result.pinning_scope:
        print(f"  UNREAPABLE, pins this checkout: {entry}")


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict, browser_name: str) -> dict:
    """Chromium rasterises every frame whole, so the screenshot baseline sees one DOM as one set of pixels."""
    if browser_name != "chromium":
        return browser_type_launch_args
    args = [*browser_type_launch_args.get("args", []), *CHROMIUM_CAPTURE_ARGS]
    return {**browser_type_launch_args, "args": args}


@pytest.fixture(autouse=True)
def _bound_default_timeouts(page) -> None:
    """Cap every Playwright action + navigation wait to _DEFAULT_TIMEOUT_MS (#61).

    Applied on the page (not context) because this scaffold's tests take the
    pytest-playwright page fixture directly — no custom context.new_page() path.
    """
    page.set_default_timeout(_DEFAULT_TIMEOUT_MS)
    page.set_default_navigation_timeout(_DEFAULT_TIMEOUT_MS)
