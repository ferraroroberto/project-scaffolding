"""How many pytest-xdist workers the gate's unit stage runs: from the core count and how busy the machine is.

Prints one integer. `0` means a serial run (no `-n`). `GATE_UNIT_WORKERS=<n>` sets the count outright,
`0` included; any other value is an error (exit 2), never a silent default.

The rule is fleet-config's (`tests/acceptance/run_history/capacity.py`), so the two gates size the same
way on a box they share: a busy machine is mostly another gate, so a quarter of the cores still goes to
this one, and past `MAX_WORKERS` the longest test module, not the worker count, sets the run's length.

Usage: python scripts/tools/unit_workers.py
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

OVERRIDE_ENV = "GATE_UNIT_WORKERS"
# One test module is a tree of short-lived processes; a worker keeps about 1.3 cores busy.
CORES_PER_WORKER = 1.5
MAX_WORKERS = 8
MIN_WORKERS = 2
# A busy machine is mostly another gate, which ends or waits on its own children: a quarter of the cores shares it.
CORES_PER_BUSY_WORKER = 4
# Long enough that one short burst does not set the whole run's pace.
SAMPLE_SECONDS = 3.0


def _cpu_times() -> tuple[int, int]:
    """`(idle, total)` CPU time of the machine so far, in 100 ns units (Windows)."""
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    windll = getattr(ctypes, "windll")
    if not windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise OSError("GetSystemTimes failed")
    return idle.value, kernel.value + user.value  # kernel time includes idle time


def cpu_busy() -> float | None:
    """The share of the machine's CPU in use now, 0 to 1; None when it cannot be read."""
    try:
        if sys.platform != "win32":
            return min(1.0, os.getloadavg()[0] / (os.cpu_count() or 1))
        idle, total = _cpu_times()
        time.sleep(SAMPLE_SECONDS)
        idle_after, total_after = _cpu_times()
    except (OSError, AttributeError):
        return None
    spent = total_after - total
    return max(0.0, min(1.0, 1 - (idle_after - idle) / spent)) if spent > 0 else None


def worker_count(cores: int, busy: float | None) -> int:
    """Workers for a machine with `cores`, of which the share `busy` is taken. An unread load counts as fully busy."""
    least = max(MIN_WORKERS, min(MAX_WORKERS, cores // CORES_PER_BUSY_WORKER))
    free = cores * (1 - (1.0 if busy is None else busy))
    return max(least, min(MAX_WORKERS, round(free / CORES_PER_WORKER)))


def main() -> int:
    raw = os.environ.get(OVERRIDE_ENV, "").strip()
    if raw:
        if not raw.isdigit():
            print(f"unit_workers: {OVERRIDE_ENV}={raw!r} is not a whole number of workers", file=sys.stderr)
            return 2
        print(int(raw))
        return 0
    busy = cpu_busy()
    cores = os.cpu_count() or 1
    workers = worker_count(cores, busy)
    load = "unread, counted as full" if busy is None else f"{busy:.0%}"
    print(f"unit_workers: {cores} cores, load {load} -> {workers} workers", file=sys.stderr)
    print(workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
