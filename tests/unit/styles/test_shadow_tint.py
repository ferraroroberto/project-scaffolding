"""No vendored shadow is pure black, fallbacks included (design.md Elevation & Depth).

A modal backdrop is a scrim and a `color-mix()` is a fill, not a shadow, so only
shadow declarations and shadow tokens are read.

test-value-exempt: reads vendored CSS and covers no source line; it failed on
the stylesheets as they were before the shadows were tinted.
"""

from __future__ import annotations

import re
from pathlib import Path

_VENDORED = Path(__file__).resolve().parents[3] / "app/webapp/static/_vendored"

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_SHADOW_DECLARATION = re.compile(
    r"(?:box-shadow|text-shadow|--[\w-]*shadow)\s*:[^;{}]*|drop-shadow\([^;{}]*", re.I
)
_PURE_BLACK = re.compile(r"(?<![\w-])black(?![\w-])|#000(?:000)?(?![0-9a-f])|rgba?\(\s*0[\s,]+0[\s,]+0(?![\d.])", re.I)


def _black_shadows(css: str) -> list[str]:
    return [m.group(0) for m in _SHADOW_DECLARATION.finditer(_COMMENT.sub("", css)) if _PURE_BLACK.search(m.group(0))]


def test_the_reader_finds_a_black_shadow_in_a_fallback() -> None:
    assert _black_shadows("a { box-shadow: var(--shadow, 0 1px 2px rgba(0, 0, 0, 0.2)); }")
    assert not _black_shadows("a { box-shadow: 0 1px 2px rgba(1, 4, 9, 0.6); }")


def test_no_vendored_shadow_is_pure_black() -> None:
    found = {
        str(path.relative_to(_VENDORED)): hits
        for path in sorted(_VENDORED.rglob("*.css"))
        if (hits := _black_shadows(path.read_text(encoding="utf-8")))
    }
    assert not found
