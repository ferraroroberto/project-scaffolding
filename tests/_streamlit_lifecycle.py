"""Streamlit lifecycle helper for the e2e regression suite.

A regression suite must run against the **current code on disk**. A Streamlit
process started earlier keeps serving stale modules even after an edit, so the
e2e session fixture force-restarts it: kill whatever holds the port, boot a
fresh ``streamlit run``, wait on ``/_stcore/health``, return the base URL.

Engine note: this is the *Streamlit instance* of the boot-or-adopt harness
rule in ``CLAUDE.md`` ("End-to-end UI testing"). A FastAPI / Flask project
swaps the launch command and the health path; the kill-port / wait-health
shape is identical.

The app runs under ``synthetic_host_env()`` (``tests/host/_synthetic_host.py``): a fake
account name and home folder, so the screenshot privacy check can find an account
name the app renders on the developer's own machine.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from src.no_window import NO_WINDOW
from tests._port_probe import listening_pids
from tests.host._synthetic_host import synthetic_host_env

_ROOT = Path(__file__).resolve().parent.parent
_APP = _ROOT / "app" / "app.py"
_MARKER = Path(__file__).resolve().parent / "_streamlit_restart_marker.txt"

# Per-project e2e port. Change this when scaffolding a new project so two
# scaffolded projects running their suites don't fight over the same port.
# Each pytest-xdist worker boots its own instance, so it takes the base port plus its index.
STREAMLIT_E2E_PORT = 8766 + int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw"))

_HEALTH_TIMEOUT = 30.0
# One fixed folder, reused by every boot, so repeated runs do not pile up synthetic homes in the temp dir.
_SYNTHETIC_ROOT = Path(tempfile.gettempdir()) / "e2e-synthetic-host"


def port_is_in_use(port: int) -> bool:
    """True if something accepts TCP connections on 127.0.0.1:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def kill_streamlit_on_port(port: int) -> None:
    """Force-kill whatever process is LISTENing on ``port`` (best effort)."""
    for pid in listening_pids(port):
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/PID", pid],
                    capture_output=True, check=False,
                    creationflags=NO_WINDOW,
                )
            else:
                # no-window-exempt: POSIX-only branch; there is no console to suppress.
                subprocess.run(["kill", "-9", pid], capture_output=True, check=False)
        except OSError:
            pass


def _wait_until(predicate: Callable[[], bool], timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.4)
    return False


def _health_ok(base_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url}/_stcore/health", timeout=2) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def _write_marker(port: int, pid: int) -> None:
    """Record the restart so a human can confirm which process is serving."""
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    line = f"streamlit e2e: pid={pid} port={port} restarted={stamp}"
    try:
        _MARKER.write_text(line + "\n", encoding="utf-8")
    except OSError:
        pass
    print(f"[e2e] {line}")


def ensure_fresh_streamlit(port: int = STREAMLIT_E2E_PORT) -> str:
    """Force a fresh ``streamlit run`` on ``port``; return its base URL.

    Kills any process already on the port, boots Streamlit headless against
    the current code, and waits for ``/_stcore/health``. Raises ``RuntimeError``
    if it doesn't come up — never returns a URL pointing at a stale process.
    """
    if port_is_in_use(port):
        kill_streamlit_on_port(port)
        if not _wait_until(lambda: not port_is_in_use(port), timeout=5.0):
            raise RuntimeError(
                f"streamlit port :{port} is still in use after kill attempt — "
                "refusing to return a possibly stale Streamlit URL"
            )

    proc = subprocess.Popen(
        [
            sys.executable, "-m", "streamlit", "run", str(_APP),
            "--server.headless", "true",
            "--server.port", str(port),
            "--browser.gatherUsageStats", "false",
        ],
        cwd=str(_ROOT),
        env=synthetic_host_env(os.environ, _SYNTHETIC_ROOT),
        creationflags=NO_WINDOW,
    )
    base_url = f"http://localhost:{port}"
    if not _wait_until(lambda: _health_ok(base_url), timeout=_HEALTH_TIMEOUT):
        proc.terminate()
        raise RuntimeError(
            f"streamlit did not pass /_stcore/health on :{port} within "
            f"{_HEALTH_TIMEOUT:.0f}s — boot failed (not a stale-cache issue)"
        )
    _write_marker(port, proc.pid)
    return base_url
