"""Every `:hover` rule in a shared stylesheet sits inside the mouse-only media query."""

from __future__ import annotations

import re
from pathlib import Path

_VENDORED = Path(__file__).resolve().parents[3] / "app/webapp/static/_vendored"
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_PRELUDE = re.compile(r"([^{};]*)([{};])")


def _unguarded_hovers(css: str) -> list[str]:
    """The selectors holding `:hover` outside `(hover: hover) and (pointer: fine)`."""
    stack: list[str] = []
    found: list[str] = []
    for text, end in _PRELUDE.findall(_COMMENT.sub("", css)):
        if end == "{":
            prelude = " ".join(text.split())
            guarded = any("(hover: hover)" in p and "(pointer: fine)" in p for p in stack)
            if ":hover" in prelude and not guarded:
                found.append(prelude)
            stack.append(prelude)
        elif end == "}":
            stack.pop()
    return found


def test_the_reader_sees_an_unguarded_hover() -> None:
    assert _unguarded_hovers(".a:hover { color: red; }") == [".a:hover"]
    assert _unguarded_hovers("@media (hover: hover) { .a:hover { color: red; } }") == [".a:hover"]
    assert _unguarded_hovers("@media (hover: hover) and (pointer: fine) { .a:hover { color: red; } }") == []


def test_no_shared_component_hovers_on_a_touch_screen() -> None:
    sheets = sorted(_VENDORED.rglob("*.css"))
    assert sheets
    hits = {s.relative_to(_VENDORED).as_posix(): h for s in sheets if (h := _unguarded_hovers(s.read_text("utf-8")))}
    assert hits == {}
