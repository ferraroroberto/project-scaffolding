"""Pytest plugin the remote gate adds to its cached venv: writes down which tests ran and which did not.

Inert unless ``REMOTE_GATE_SKIPS_FILE`` names a file. ``remote_gate_host.py`` sets
it and copies this module into the venv. One JSON object per line: a skipped test
or module, a test left out by ``-m`` or ``-k``, a test that ran (a gate may split a
suite over passes, each leaving out what another runs) and one ``session`` row per
run, so "nothing was skipped" differs from "no pytest run reported". Python 3.9
compatible.
"""

from __future__ import annotations

import json
import os
from typing import Any

FILE_ENV = "REMOTE_GATE_SKIPS_FILE"
OWNER_ENV = "REMOTE_GATE_SKIPS_OWNER"


class SkipLog:
    """Appends rows for one pytest process."""

    def __init__(self, path: str, worker: str) -> None:
        self.path, self.worker = path, worker

    def write(self, kind: str, node: str = "", reason: str = "") -> None:
        # runtime-write-exempt: the caller-named report file, in the host's disposable work folder
        with open(self.path, "a", encoding="utf-8") as out:
            out.write(json.dumps({"kind": kind, "id": node, "reason": reason}) + "\n")

    def pytest_deselected(self, items: Any) -> None:
        # Every xdist worker collects the whole suite; the first one speaks for all.
        if self.worker in ("", "gw0"):
            for item in items:
                marked = item.get_closest_marker("windows_only") is not None
                self.write("deselected", item.nodeid, "windows_only" if marked else "by option")

    def _report(self, report: Any) -> None:
        # Under xdist the controller receives every worker's reports.
        if self.worker:
            return
        if report.skipped and not hasattr(report, "wasxfail"):
            where = report.longrepr
            reason = where[2] if isinstance(where, tuple) else str(where)
            self.write("skipped", report.nodeid, reason.replace("Skipped: ", "", 1))
        elif getattr(report, "when", None) == "call":
            self.write("ran", report.nodeid)

    pytest_runtest_logreport = _report
    pytest_collectreport = _report


def pytest_configure(config: Any) -> None:
    path = os.environ.get(FILE_ENV)
    if not path:
        return
    worker = getattr(config, "workerinput", {}).get("workerid", "")
    # A pytest started by a test of the gate is that test's business, not coverage of the gate.
    if not worker and os.environ.setdefault(OWNER_ENV, str(os.getpid())) != str(os.getpid()):
        return
    log = SkipLog(path, worker)
    if not worker:
        log.write("session")
    config.pluginmanager.register(log, "remote-gate-skip-log")
