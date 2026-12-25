"""The vendored recorder's take paths, driven under Node.

`_recorder_probe.mjs` loads the real `recorder.js` against a fake
`MediaRecorder` and `getUserMedia` and asserts each path: recording before the
session answers, held chunks flushed in order, a session that never opens, a
stop while it opens, cancel, double taps, a refused mic and the mic release.
Node is part of the gate's toolchain, so its absence fails here rather than
skipping.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
RECORDER = REPO_ROOT / "app" / "webapp" / "static" / "_vendored" / "controls" / "recorder" / "recorder.js"
PROBE = Path(__file__).resolve().parent / "_recorder_probe.mjs"


def test_recorder_take_paths_hold_under_node() -> None:
    node = shutil.which("node")
    assert node, "node is required to run the recorder test"
    done = subprocess.run(
        [node, str(PROBE), str(RECORDER)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
