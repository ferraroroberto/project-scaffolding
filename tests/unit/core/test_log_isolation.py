"""A test run must leave the checkout's live log byte-identical."""

from __future__ import annotations

import logging
import shutil
from logging.handlers import RotatingFileHandler
from pathlib import Path

from src import get_logger
from src.logfiles.log_isolation import live_log_handlers, redirect_logs


def test_no_handler_writes_under_this_checkout_during_tests() -> None:
    """The guard: fails without the line in tests/conftest.py, since the app logger opens data/logs/app.log."""
    get_logger("guard").debug("guard")
    assert live_log_handlers() == []


def test_open_and_later_handlers_move_and_the_live_log_is_untouched(tmp_path: Path) -> None:
    live, temp, outside = tmp_path / "checkout", tmp_path / "temp", tmp_path / "elsewhere"
    for folder in (live / "logs", temp, outside):
        folder.mkdir(parents=True)
    (live / "logs" / "app.log").write_bytes(b"real history\n")
    log = logging.getLogger("log-isolation-test")
    log.propagate = False
    opened = RotatingFileHandler(live / "logs" / "app.log", maxBytes=60, backupCount=1, encoding="utf-8")
    log.addHandler(opened)
    restore = redirect_logs(live, temp)
    try:
        later = logging.FileHandler(live / "logs" / "later.log", delay=True)
        other = logging.FileHandler(outside / "other.log")
        log.addHandler(later)
        log.addHandler(other)
        for _ in range(10):
            log.warning("fixture line that would rotate the real file out")
        assert live_log_handlers(live) == []
        assert Path(other.baseFilename) == outside / "other.log"
        assert sorted(p.name for p in (temp / "logs").iterdir()) == ["app.log", "app.log.1", "later.log"]
    finally:
        restore()
        for handler in list(log.handlers):
            log.removeHandler(handler)
            handler.close()
    assert (live / "logs" / "app.log").read_bytes() == b"real history\n"
    assert [p.name for p in (live / "logs").iterdir()] == ["app.log"]


def test_a_handler_the_registry_forgot_is_still_closed_and_still_seen(tmp_path: Path, monkeypatch) -> None:
    """``dictConfig`` (uvicorn calls it) empties logging's registry; an attached handler reopens on its next record."""
    live, temp = tmp_path / "checkout", tmp_path / "temp"
    live.mkdir()
    temp.mkdir()
    log = logging.getLogger("log-isolation-forgotten")
    log.propagate = False
    restore = redirect_logs(live, temp)
    handler = logging.FileHandler(live / "app.log")
    log.addHandler(handler)
    try:
        monkeypatch.setattr(logging, "_handlerList", [])
        log.warning("line")
        handler.baseFilename, moved = str(live / "app.log"), handler.baseFilename
        assert live_log_handlers(live) == [str(live / "app.log")]
        handler.baseFilename = moved
    finally:
        restore()
        log.removeHandler(handler)
    shutil.rmtree(temp)
    assert not temp.exists()
