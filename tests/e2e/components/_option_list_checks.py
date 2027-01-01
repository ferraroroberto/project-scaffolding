"""Checks for the option list.

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. They pin the contract: hover and keyboard focus are the one
grey with no ring, the selected row is the accent tint, the last row is as tall as
the others inside the clipping group, and the keyboard moves without picking.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import rgba
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style

_LIST = "#demoOptionList"
_CHOSEN = "#demoOptionChosen"
_HOVER = {"light": "rgb(234, 238, 242)", "dark": "rgb(33, 38, 45)"}


def _option(value: str) -> str:
    return f'{_LIST} .option[data-value="{value}"]'


def check_option_list_states_in_both_themes(gallery: Page) -> None:
    """option-list: hover is the grey, the selected row the accent tint, also under the pointer."""
    for theme in ("light", "dark"):
        _set_theme(gallery, theme)
        gallery.locator(_option("basil")).hover()
        assert _style(gallery, _option("basil"), "backgroundColor") == _HOVER[theme]
        tint = _style(gallery, _option("sage"), "backgroundColor")
        assert 0 < rgba(tint)[3] < 1, tint
        gallery.locator(_option("sage")).hover()
        assert _style(gallery, _option("sage"), "backgroundColor") == tint
        gallery.locator(_option("mint")).hover()
        assert rgba(_style(gallery, _option("mint"), "backgroundColor"))[3] == 0


def check_option_list_rows_are_even_inside_the_clipped_group(gallery: Page) -> None:
    """option-list: the group clips its corners and every row, the last too, is one height."""
    heights = gallery.eval_on_selector_all(
        f"{_LIST} .option", "els => els.map(e => e.getBoundingClientRect().height)")
    assert len(set(heights)) == 1 and heights[0] >= 44, heights
    assert _style(gallery, _LIST, "borderTopLeftRadius") == "20px"
    assert _style(gallery, _LIST, "overflowX") == "hidden"


def check_option_list_keyboard_moves_then_picks(gallery: Page) -> None:
    """option-list: arrows and Home / End move with the hover fill and no ring; only Enter picks."""
    sage = gallery.locator(_option("sage"))
    sage.focus()
    gallery.keyboard.press("ArrowDown")
    mint = gallery.locator(_option("mint"))
    expect(mint).to_be_focused()
    assert _style(gallery, _option("mint"), "outlineStyle") == "none"
    assert _style(gallery, _option("mint"), "backgroundColor") == _HOVER["light"]
    # An off option is reachable and does nothing.
    gallery.keyboard.press("Enter")
    expect(sage).to_have_attribute("aria-selected", "true")
    gallery.keyboard.press("End")
    gallery.keyboard.press("ArrowDown")
    expect(gallery.locator(_option("basil"))).to_be_focused()
    expect(gallery.locator(_CHOSEN)).to_have_text("Chosen: sage")
    gallery.keyboard.press("Enter")
    expect(gallery.locator(_CHOSEN)).to_have_text("Chosen: basil")
    expect(gallery.locator(_option("basil"))).to_have_attribute("aria-selected", "true")
    expect(sage).to_have_attribute("aria-selected", "false")
    expect(gallery.locator(f'{_LIST} .option[tabindex="0"]')).to_have_count(1)


def run_option_list_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    for check in (
        check_option_list_states_in_both_themes,
        check_option_list_rows_are_even_inside_the_clipped_group,
        check_option_list_keyboard_moves_then_picks,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
