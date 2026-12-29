"""The gate's unit-stage worker count, and the per-worker port blocks that keep parallel workers apart."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from scripts.tools import unit_workers as uw
from src.no_window import NO_WINDOW
from tests import _free_port

SCRIPT = "scripts/tools/unit_workers.py"


@pytest.mark.parametrize(("cores", "busy", "expected"), [
    (16, 0.0, 8),    # an idle box is capped: past 8 the longest module sets the run's length
    (16, 0.5, 5),
    (16, 0.95, 4),   # a busy box still gives this gate a quarter of the cores
    (16, None, 4),   # an unread load counts as fully busy, never as idle
    (4, 0.0, 3),
    (2, 1.0, 2),
])
def test_worker_count_follows_the_cores_and_the_load(cores: int, busy: float | None, expected: int) -> None:
    assert uw.worker_count(cores, busy) == expected


@pytest.mark.parametrize(("value", "code", "out"), [("0", 0, "0"), ("3", 0, "3"), ("many", 2, "")])
def test_the_override_sets_the_count_or_fails_loud(value: str, code: int, out: str) -> None:
    done = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, check=False,
                          env={**os.environ, uw.OVERRIDE_ENV: value}, creationflags=NO_WINDOW)
    assert (done.returncode, done.stdout.strip()) == (code, out)


@pytest.mark.parametrize("worker", ["gw0", "gw1", "gw7"])
def test_each_worker_picks_from_its_own_block(monkeypatch: pytest.MonkeyPatch, worker: str) -> None:
    monkeypatch.setenv("PYTEST_XDIST_WORKER", worker)
    start = _free_port.PORT_BASE + int(worker[2:]) * _free_port.PORT_BLOCK
    assert start <= _free_port.free_port() < start + _free_port.PORT_BLOCK
