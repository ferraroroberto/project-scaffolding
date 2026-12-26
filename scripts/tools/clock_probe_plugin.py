"""Pytest plugin that runs a suite with the process clock moved forward.

The shifted-clock probe of ``docs/testing/test-clocks.md``. It needs
``time-machine`` on ``PYTHONPATH``, not in the probed repo's venv:
``time-machine`` patches the clock in C, so lazy imports under the shift do not
crash collection, and the clock keeps ticking so timeouts still expire.

``CLOCK_PROBE_DAYS`` sets the shift (default 800); ``0`` gives the unshifted
run to compare against. File times move with the clock (``os.stat`` adds the
shift, ``os.scandir`` entries included, and ``os.utime`` removes it), else every
just-written file reads as 800 days old.

``pytest -p clock_probe_plugin`` shifts the test process. A ``sitecustomize.py``
in the throwaway folder that calls :func:`start` also shifts every Python child
that inherits the environment, which covers suites made of standalone scripts.
"""

import datetime as dt
import functools
import os
import time

import time_machine

DEFAULT_DAYS = 800
_TIME_FIELDS = ("st_atime", "st_mtime", "st_ctime", "st_birthtime")

_traveller = None
_originals = {}


def _shift_stat(result, seconds):
    cls, (sequence, fields) = result.__reduce__()
    sequence = list(sequence)
    for index in (7, 8, 9):  # the whole-second atime, mtime and ctime
        sequence[index] += seconds
    for name in _TIME_FIELDS:
        if name in fields:
            fields[name] += seconds
        if f"{name}_ns" in fields:
            fields[f"{name}_ns"] += seconds * 1_000_000_000
    return cls(sequence, fields)


class _ShiftedEntry:
    """A ``DirEntry`` whose ``stat`` moves with the clock (the type is closed)."""

    def __init__(self, entry, seconds):
        self._entry, self._seconds = entry, seconds

    def __getattr__(self, name):
        return getattr(self._entry, name)

    def __fspath__(self):
        return self._entry.path

    def stat(self, **kwargs):
        return _shift_stat(self._entry.stat(**kwargs), self._seconds)


class _ShiftedScandir:
    def __init__(self, entries, seconds):
        self._entries, self._seconds = entries, seconds

    def __iter__(self):
        return self

    def __next__(self):
        return _ShiftedEntry(next(self._entries), self._seconds)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        self._entries.close()


def _shift_file_times(seconds):
    for name in ("stat", "lstat", "fstat"):
        real = _originals[name] = getattr(os, name)

        def shifted(*args, _real=real, **kwargs):
            return _shift_stat(_real(*args, **kwargs), seconds)

        setattr(os, name, functools.wraps(real)(shifted))

    real_scandir = _originals["scandir"] = os.scandir

    @functools.wraps(real_scandir)
    def scandir(*args):
        return _ShiftedScandir(real_scandir(*args), seconds)

    os.scandir = scandir

    real_utime = _originals["utime"] = os.utime

    @functools.wraps(real_utime)
    def utime(path, times=None, **kwargs):
        if times is not None:
            times = tuple(value - seconds for value in times)
        if "ns" in kwargs:
            kwargs["ns"] = tuple(value - seconds * 1_000_000_000 for value in kwargs["ns"])
        return real_utime(path, times, **kwargs)

    os.utime = utime


def start():
    """Shift this process once; the plugin and a ``sitecustomize`` both call it."""
    global _traveller
    days = int(os.environ.get("CLOCK_PROBE_DAYS", DEFAULT_DAYS))
    if days and _traveller is None:
        target = dt.datetime.now(dt.UTC) + dt.timedelta(days=days)
        _traveller = time_machine.travel(target, tick=True)
        _traveller.start()
        # The clock ticks from its first read, so read it now: a later first
        # read would leave this process behind its parent and children.
        time.time()
        _shift_file_times(days * 86400)


def pytest_configure(config):
    """Start the shift before collection, so import-time dates move too."""
    start()


def pytest_report_header(config):
    return f"clock probe: today is {dt.date.today().isoformat()}"


def pytest_unconfigure(config):
    global _traveller
    if _traveller is not None:
        _traveller.stop()
        _traveller = None
    while _originals:
        name, real = _originals.popitem()
        setattr(os, name, real)
