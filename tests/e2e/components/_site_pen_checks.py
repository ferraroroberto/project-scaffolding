"""Geometry of the vendored static-site `site-pen` marker against the text after it.

Punctuation straight after a marked word takes the heading colour, not the
marker's ink, so the painted stroke must end before it. Each case renders the
real `site-tokens.css` and `site-pen.css` on a bare heading at one width.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from functools import partial

from playwright.sync_api import Page

from tests.e2e._cases import Cases
from tests.e2e.conftest import STATIC_DIR

_SITE_VENDORED = STATIC_DIR.parents[1] / "site" / "static" / "_vendored"
_WIDTHS = (390, 1280)

# The mark's painted box, its word's glyphs, and the glyph that follows it.
_MEASURE = """mark => {
  const glyphs = (node, end) => {
    const range = document.createRange();
    range.setStart(node, 0);
    range.setEnd(node, end);
    return range.getBoundingClientRect();
  };
  const box = mark.getBoundingClientRect(), word = glyphs(mark.firstChild, mark.firstChild.length);
  return {
    left: word.left - box.left,
    right: box.right - word.right,
    gap: glyphs(mark.nextSibling, 1).left - box.right,
    em: parseFloat(getComputedStyle(mark).fontSize),
  };
}"""


def _check_the_marker_ends_before_the_next_character(
    new_page: Callable[..., AbstractContextManager[Page]], width: int
) -> None:
    css = "".join(
        (_SITE_VENDORED / name / f"{name}.css").read_text(encoding="utf-8")
        for name in ("site-tokens", "site-pen")
    )
    with new_page(viewport={"width": width, "height": 800}) as page:
        page.set_content(
            f"<!doctype html><style>{css}</style>"
            '<h1>Draw <mark class="hl hl-marker">clearly</mark>, then</h1>'
            '<h1>One <mark class="hl hl-marker">rule</mark>: this</h1>'
        )
        marks = page.locator(".hl-marker").all()
        assert len(marks) == 2
        for mark in marks:
            m = mark.evaluate(_MEASURE)
            assert m["gap"] >= -0.5, f"the next character sits {-m['gap']:.1f}px on the marker"
            # The stroke keeps its overhang on both sides of the word.
            for side in ("left", "right"):
                assert abs(m[side] - 0.15 * m["em"]) <= 1, f"{side} overhang changed: {m}"


def run_site_pen_cases(c: Cases, new_page: Callable[..., AbstractContextManager[Page]]) -> None:
    for width in _WIDTHS:
        check = partial(_check_the_marker_ends_before_the_next_character, new_page, width)
        with c.case(f"site_pen_marker_{width}"):
            check()
