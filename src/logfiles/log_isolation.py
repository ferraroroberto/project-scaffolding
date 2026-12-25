"""Keep a test run out of the app's live log: file handlers under the checkout write to a temp folder.

One line in ``tests/conftest.py`` turns it on::

    from src.logfiles.log_isolation import pytest_configure  # noqa: F401

It moves the handlers already open and every ``logging.FileHandler`` (rotating
ones included) created afterwards, whenever its file is inside the checkout. A
handler elsewhere, such as under ``tmp_path``, is left alone. The guard is one
test, after the app's logger has been configured::

    assert live_log_handlers() == []

A process a test starts (an e2e autoboot) is a second interpreter: it follows
the run only when its own log setup calls :func:`follow_test_redirect` first.
Code that opens a log file without ``logging`` is not covered.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

# The run's temp log folder, inherited by every process a test starts.
TEST_LOG_DIR_ENV = "FLEET_TEST_LOG_DIR"


def _repo_root() -> Path:
    # Imported on use: an app's logger setup imports this module in production, where
    # build_info's git capture at import is not wanted for a redirect that never happens.
    from src.build_info import repo_root

    return repo_root()


def _real(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _inside(path: str, folder: str) -> bool:
    return _real(path).startswith(_real(folder).rstrip(os.sep) + os.sep)


def _file_handlers() -> list[logging.FileHandler]:
    """Every file handler in logging's registry or attached to a logger.

    Both are read: ``dictConfig`` empties the registry, and a handler left on its logger
    reopens its file on the next record.
    """
    found: list[object] = [ref() for ref in list(getattr(logging, "_handlerList"))]
    for logger in [logging.root, *list(logging.root.manager.loggerDict.values())]:
        found += getattr(logger, "handlers", [])
    return list({id(h): h for h in found if isinstance(h, logging.FileHandler)}.values())


def _point(handler: logging.FileHandler, target: str) -> None:
    """Make ``handler`` open ``target`` on its next record."""
    handler.acquire()
    try:
        stream = handler.stream
        if stream is not None:
            stream.close()
            setattr(handler, "stream", None)
        handler.baseFilename = target
    finally:
        handler.release()


def live_log_handlers(live_root: Path | None = None) -> list[str]:
    """The files under the checkout that a handler would write to now."""
    root = str(live_root or _repo_root())
    return sorted(h.baseFilename for h in _file_handlers() if _inside(h.baseFilename, root))


def redirect_logs(live_root: Path, temp_dir: Path) -> Callable[[], None]:
    """Send every file handler under ``live_root`` to ``temp_dir``, now and from here on.

    Returns the undo. It leaves a moved handler writing to the null device, never
    back to the live file: a record emitted while the run shuts down is test output.
    """
    root, temp = str(live_root), str(temp_dir)

    def moved(filename: str | os.PathLike[str]) -> str:
        path = os.path.abspath(os.fspath(filename))
        if not _inside(path, root) or _inside(path, temp):
            return path
        target = os.path.join(temp, os.path.relpath(_real(path), _real(root)))
        os.makedirs(os.path.dirname(target), exist_ok=True)  # runtime-write-exempt: under the run's temp folder
        return target

    original = logging.FileHandler.__init__
    # Held until the undo, which must close each one wherever logging has put it since: an open
    # file keeps Windows from removing the temp folder.
    held: list[logging.FileHandler] = []

    def redirecting(handler: logging.FileHandler, filename: Any, *args: Any, **kwargs: Any) -> None:
        target = moved(filename)
        original(handler, target, *args, **kwargs)
        if _inside(target, temp):
            held.append(handler)

    setattr(logging.FileHandler, "__init__", redirecting)
    for handler in _file_handlers():
        target = moved(handler.baseFilename)
        if target != handler.baseFilename:
            _point(handler, target)
            held.append(handler)

    def restore() -> None:
        setattr(logging.FileHandler, "__init__", original)
        for handler in held:
            _point(handler, os.devnull)
        held.clear()

    return restore


def follow_test_redirect() -> None:
    """In a process a test run started, send its log files to the run's temp folder. Else nothing."""
    temp = os.environ.get(TEST_LOG_DIR_ENV)
    if temp:
        redirect_logs(_repo_root(), Path(temp))


def pytest_configure(config: Any) -> None:
    """The pytest hook: redirect for the whole session, one temp folder per worker."""
    temp = Path(tempfile.mkdtemp(prefix="test-logs-"))
    restore = redirect_logs(_repo_root(), temp)
    previous = os.environ.get(TEST_LOG_DIR_ENV)
    os.environ[TEST_LOG_DIR_ENV] = str(temp)

    def cleanup() -> None:
        if previous is None:
            os.environ.pop(TEST_LOG_DIR_ENV, None)
        else:
            os.environ[TEST_LOG_DIR_ENV] = previous
        restore()
        shutil.rmtree(temp, ignore_errors=True)

    config.add_cleanup(cleanup)
