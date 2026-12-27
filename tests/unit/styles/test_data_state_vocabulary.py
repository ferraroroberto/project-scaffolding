"""A vendored stylesheet's ``data-state`` holds only the shared async or interaction words.

The design contract reserves the attribute for one vocabulary, read across a
whole app at once: a component that styles its own words there passes alone and
fails the design lint of every app that shows loading or error states.
"""

from __future__ import annotations

import re
from pathlib import Path

VENDORED = Path(__file__).resolve().parents[3] / "app" / "webapp" / "static" / "_vendored"
# design.md's async states, then the interaction states the design lint accepts beside them.
SHARED = {"loading", "ready", "empty", "stale", "error"} | {
    "open", "closed", "checked", "unchecked", "on", "off", "active", "inactive",
    "expanded", "collapsed", "visible", "hidden", "selected",
}


def test_no_vendored_stylesheet_uses_its_own_data_state_words() -> None:
    sheets = list(VENDORED.rglob("*.css"))
    assert sheets
    strays = {
        f"{sheet.relative_to(VENDORED).as_posix()}: {word}"
        for sheet in sheets
        for word in re.findall(r"\[data-state=[\"']?([\w-]+)", sheet.read_text(encoding="utf-8"))
        if word not in SHARED
    }
    assert not strays, "give the component an attribute of its own (rec-wave has data-signal)"
