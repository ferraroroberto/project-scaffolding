"""Checks for the inline reference link.

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. They pin the contract: accent text with no fill, border or
resting underline at AA in both themes, a 44px hit area that leaves the line box as it was,
a visible focus ring and a name that truncates without clipping the hit area.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast as _contrast
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e._geometry import assert_min_target, assert_no_horizontal_overflow, assert_no_overlap

_PHONE = {"width": 390, "height": 844}
_AA = 4.5
_PROSE = "#demoRefProse"
_LINK = "#demoRefProse .reference-link"
_ROWS = "#demoRefList .reference-link"
_CLEAR = "rgba(0, 0, 0, 0)"


def check_reference_link_is_plain_accent_text_in_both_themes(gallery: Page) -> None:
    """reference-link: no fill, no border, accent text at AA on the card and on a filled row, underlined on hover only, both themes."""
    for theme, accent, card, fill in (
        ("light", "rgb(5, 80, 174)", "rgb(255, 255, 255)", "rgb(246, 248, 250)"),
        ("dark", "rgb(88, 166, 255)", "rgb(22, 27, 34)", "rgb(33, 38, 45)"),
    ):
        if theme == "dark":
            _set_theme(gallery, "dark")
        assert _style(gallery, _LINK, "color") == accent
        assert _style(gallery, _LINK, "backgroundColor") == _CLEAR
        assert _style(gallery, _LINK, "borderTopWidth") == "0px"
        gallery.mouse.move(0, 0)
        assert _style(gallery, _LINK, "textDecorationLine") == "none"
        gallery.locator(_LINK).hover()
        assert _style(gallery, _LINK, "textDecorationLine") == "underline"
        for ground in (card, fill):
            ratio = _contrast(accent, ground, ground)
            assert ratio >= _AA, f"{theme} link {ratio:.2f}:1 on {ground}"


def check_reference_link_reaches_44px_without_growing_the_line(gallery: Page) -> None:
    """reference-link: the paragraph is as tall with the link as with plain text, and the target is 44px."""
    gallery.set_viewport_size(_PHONE)
    rows = gallery.locator(_ROWS)
    rows.first.scroll_into_view_if_needed()
    assert_min_target(rows)
    assert_no_overlap(rows)
    plain, with_link = gallery.evaluate(
        """([prose, link]) => {
          const p = document.querySelector(prose);
          const a = document.querySelector(link);
          const withLink = p.getBoundingClientRect().height;
          a.replaceWith(document.createTextNode(a.textContent));
          return [p.getBoundingClientRect().height, withLink];
        }""",
        [_PROSE, _LINK],
    )
    assert with_link == plain, f"the link grew the line: {plain} -> {with_link}"


def check_reference_link_focus_ring_and_truncation(gallery: Page) -> None:
    """reference-link: the keyboard ring shows; a long name truncates inside the link, never the page."""
    gallery.set_viewport_size(_PHONE)
    gallery.locator(_LINK).focus()
    gallery.keyboard.press("Shift+Tab")
    gallery.keyboard.press("Tab")
    assert _style(gallery, _LINK, "outlineStyle") == "solid"
    assert _style(gallery, _LINK, "outlineWidth") == "2px"
    text = "#demoRefTruncate .reference-link-text"
    assert gallery.evaluate(
        "s => { const e = document.querySelector(s); return e.scrollWidth > e.clientWidth; }", text
    ), "the long name did not truncate"
    assert _style(gallery, "#demoRefTruncate", "overflow") == "visible"
    assert_no_horizontal_overflow(gallery)


def run_reference_link_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run every reference-link check as its own case, each on a freshly loaded gallery."""
    for check in (
        check_reference_link_is_plain_accent_text_in_both_themes,
        check_reference_link_reaches_44px_without_growing_the_line,
        check_reference_link_focus_ring_and_truncation,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
