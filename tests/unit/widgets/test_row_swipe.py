"""The action-row swipe's decisions, driven under Node.

`_row_swipe_probe.mjs` loads the real `swipe.js`, whose thresholds, axis lock,
edge guard and release outcome are plain functions of numbers. The gesture on a
real row is `tests/e2e/components/_action_row_parts_checks.py`. Node is part of
the gate's toolchain, so its absence fails here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE = REPO_ROOT / "app/webapp/static/_vendored/controls/action-row/swipe.js"
PROBE = Path(__file__).resolve().parent / "_row_swipe_probe.mjs"

_ROW = 400  # px: 55% is 220, 30% is 120
_BOTH: dict[str, Any] = {"leading": {}, "trailing": {}}
_LEADING: dict[str, Any] = {"leading": {}, "trailing": None}
_TRAILING: dict[str, Any] = {"leading": None, "trailing": {}}

_CASES: list[tuple[list[Any], Any]] = [
    # Undecided inside the dead zone; horizontal only when it clearly dominates.
    (["lockAxis", 7, 0], None),
    (["lockAxis", -7, 5], None),
    (["lockAxis", -12, 2], "x"),
    (["lockAxis", 12, 8], "x"),
    (["lockAxis", 11, 8], None),
    (["lockAxis", 9, 9], "y"),
    (["lockAxis", 3, -30], "y"),
    # The left edge belongs to the system back gesture.
    (["startsInEdge", 23], True),
    (["startsInEdge", 24], False),
    # Never toward a side with no action, never past the row.
    (["clampOffset", 50, _ROW, _TRAILING], 0),
    (["clampOffset", -50, _ROW, _LEADING], 0),
    (["clampOffset", 900, _ROW, _BOTH], _ROW),
    (["clampOffset", -900, _ROW, _BOTH], -_ROW),
    (["clampOffset", -120, _ROW, _BOTH], -120),
    (["isArmed", 221, _ROW], True),
    (["isArmed", 219, _ROW], False),
    (["isArmed", -221, _ROW], True),
    # A full swipe commits at any speed; a flick needs speed, distance and direction.
    (["release", 221, 0, _ROW, False], "commit"),
    (["release", -221, 0, _ROW, False], "commit"),
    (["release", 120, 0.5, _ROW, False], "commit"),
    (["release", -120, -0.5, _ROW, False], "commit"),
    (["release", 120, 0.4, _ROW, False], "open"),
    (["release", 120, -0.8, _ROW, False], "open"),
    (["release", 119, 2, _ROW, False], "open"),
    # Short of the rest-open distance it closes.
    (["release", 44, 0, _ROW, False], "open"),
    (["release", 43, 0, _ROW, False], "close"),
    (["release", 0, 3, _ROW, False], "close"),
    # A disabled action never commits, but still opens to say why.
    (["release", 380, 2, _ROW, True], "open"),
    (["release", 20, 0, _ROW, True], "close"),
]


def test_swipe_decisions_follow_the_design_tokens() -> None:
    node = shutil.which("node")
    assert node, "node is required to run the swipe test"
    done = subprocess.run(
        [node, str(PROBE), str(MODULE), json.dumps([call for call, _ in _CASES])],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["SWIPE"] == {
        "deadZone": 8, "axisRatio": 1.5, "edgeGuard": 24, "paneWidth": 88, "restOpenAt": 44,
        "commitAt": 0.55, "flickDistance": 0.3, "flickVelocity": 0.5,
    }
    wrong = [(call, want, got) for (call, want), got in zip(_CASES, out["results"], strict=True) if got != want]
    assert not wrong, wrong
