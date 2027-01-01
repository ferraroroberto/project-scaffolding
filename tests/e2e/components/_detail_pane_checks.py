"""Checks for the detail pane.

`test_vendored_components.py` runs them as cases over the `demo.html` gallery. They
pin the contract: a 1 : 1.5 split with an empty state at the wide layout, a sheet
on a phone, the open row in the accent tint under the pointer too, a last row no
taller than the others, and one card that survives a change of layout.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import rgba
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e.conftest import load_gallery

_ROWS = "#demoDetailRows .action-row"
_PANE = "#demoDetailPane"
_SHEET = "#demoDetailSheet"
_TITLE = "#demoDetailTitle"
_HOVER = {"light": "rgb(234, 238, 242)", "dark": "rgb(33, 38, 45)"}
_WIDE = {"width": 1280, "height": 900}
_NARROW = {"width": 900, "height": 900}
_PHONE = {"width": 390, "height": 844}


def _row(n: int) -> str:
    return f"{_ROWS}:nth-child({n})"


def _tap(page: Page, n: int) -> None:
    page.locator(f"{_row(n)} .action-row-main").click()


def _assert_only_open(page: Page, n: int) -> None:
    expect(page.locator(f"{_ROWS}.is-open")).to_have_count(1)
    expect(page.locator(f"{_row(n)}.is-open [aria-current='true']")).to_have_count(1)


def check_detail_pane_split_and_empty_state(page: Page) -> None:
    """detail-pane: wide is list and pane 1 : 1.5, and the pane says what to do until a row opens."""
    page.set_viewport_size(_WIDE)
    widths = page.eval_on_selector_all(
        "#demoDetailSplit > .detail-split-list, #demoDetailPane",
        "els => els.map(e => e.getBoundingClientRect().width)")
    assert abs(widths[1] / widths[0] - 1.5) < 0.01, widths
    expect(page.locator(f"{_PANE} .empty-state")).to_be_visible()
    _tap(page, 2)
    expect(page.locator(f"{_PANE} .empty-state")).to_be_hidden()
    expect(page.locator(f"{_PANE} {_TITLE}")).to_have_text("Sage")
    expect(page.locator("dialog[open]")).to_have_count(0)
    page.locator(f"{_PANE} .detail-close").click()
    expect(page.locator(f"{_PANE} .empty-state")).to_be_visible()
    expect(page.locator(f"{_ROWS}.is-open")).to_have_count(0)
    expect(page.locator(f"{_row(2)} .action-row-main")).to_be_focused()


def check_detail_pane_open_row_is_selected(page: Page) -> None:
    """detail-pane: the open row is the accent tint, hovered too; another row hovers in the grey."""
    page.set_viewport_size(_WIDE)
    last = page.locator(_ROWS).count()
    _tap(page, 1)
    _tap(page, last)
    _assert_only_open(page, last)
    page.locator(_TITLE).click()
    for theme in ("light", "dark"):
        _set_theme(page, theme)
        page.mouse.move(0, 0)
        tint = _style(page, _row(last), "backgroundColor")
        assert 0 < rgba(tint)[3] < 1, tint
        page.locator(_row(last)).hover()
        assert _style(page, _row(last), "backgroundColor") == tint
        page.locator(_row(2)).hover()
        assert _style(page, _row(2), "backgroundColor") == _HOVER[theme]
    # The content height: a row after the first also carries the 1px divider.
    heights = page.eval_on_selector_all(_ROWS, "els => els.map(e => e.clientHeight)")
    assert len(set(heights[1:])) == 1, heights
    assert _style(page, "#demoDetailSplit .action-list", "overflowX") == "hidden"


def check_detail_pane_header_stays_and_escape_closes(page: Page) -> None:
    """detail-pane: the close stays in view over a long detail, each open starts at the top, Escape closes."""
    page.set_viewport_size(_WIDE)
    _tap(page, 1)
    page.eval_on_selector(_PANE, "el => { el.scrollTop = 500; }")
    assert page.eval_on_selector(_PANE, "el => el.scrollTop") == 500
    offset = page.evaluate(
        "([a, b]) => document.querySelector(a).getBoundingClientRect().top"
        " - document.querySelector(b).getBoundingClientRect().top",
        [f"{_PANE} .detail-header", _PANE])
    assert 0 <= offset <= 1, offset
    _tap(page, 1)
    assert page.eval_on_selector(_PANE, "el => el.scrollTop") == 0
    page.locator(f"{_PANE} .detail-close").focus()
    page.keyboard.press("Escape")
    assert page.evaluate("window.__detailPane.isOpen()") is False
    expect(page.locator(f"{_row(1)} .action-row-main")).to_be_focused()


def check_detail_pane_card_moves_with_the_layout(page: Page) -> None:
    """detail-pane: narrowing opens the sheet and widening docks it, on one card, with the row still open."""
    page.set_viewport_size(_WIDE)
    _tap(page, 3)
    page.eval_on_selector(f"{_PANE} .detail-card", "el => { el.dataset.probe = 'same'; }")
    for _ in range(2):
        page.set_viewport_size(_NARROW)
        expect(page.locator(f"{_SHEET}[open] .detail-card[data-probe='same']")).to_be_visible()
        expect(page.locator(_PANE)).to_be_hidden()
        page.set_viewport_size(_WIDE)
        expect(page.locator(f"{_PANE} .detail-card[data-probe='same']")).to_be_visible()
        expect(page.locator("dialog[open]")).to_have_count(0)
    _assert_only_open(page, 3)
    # A list drawn again hands over its new row.
    page.evaluate(
        "sel => { const old = document.querySelector(sel); const row = old.cloneNode(true);"
        " row.classList.remove('is-open'); old.replaceWith(row); window.__detailPane.update({ row }); }",
        _row(3))
    _assert_only_open(page, 3)
    # Hidden with its tab, it closes rather than cover the tab that is showing.
    page.eval_on_selector("#demoDetailSplit", "el => { el.hidden = true; }")
    page.set_viewport_size(_NARROW)
    page.wait_for_function("() => !window.__detailPane.isOpen()")
    expect(page.locator("dialog[open]")).to_have_count(0)


def check_detail_pane_is_a_sheet_on_a_phone(page: Page) -> None:
    """detail-pane: on a phone the row opens a full-height sheet; x and Escape close it and free the row."""
    expect(page.locator(_PANE)).to_be_hidden()
    heights = []
    for n, leave in ((1, "click"), (2, "Escape")):
        page.locator(f"{_row(n)} .action-row-main").tap()
        expect(page.locator(f"{_SHEET}[open]")).to_be_visible()
        expect(page.locator(_TITLE)).to_be_focused()
        _assert_only_open(page, n)
        box = page.locator(_SHEET).bounding_box()
        assert box is not None
        heights.append(box["height"])
        if leave == "click":
            page.locator(f"{_SHEET} .detail-close").tap()
        else:
            page.keyboard.press(leave)
        expect(page.locator(_SHEET)).to_be_hidden()
        expect(page.locator(f"{_ROWS}.is-open")).to_have_count(0)
    assert heights[0] == heights[1] > 0.85 * _PHONE["height"], heights


def run_detail_pane_cases(
    c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]],
    new_page: Callable[..., AbstractContextManager[Page]], static_server: str,
) -> None:
    for check in (
        check_detail_pane_split_and_empty_state,
        check_detail_pane_open_row_is_selected,
        check_detail_pane_header_stays_and_escape_closes,
        check_detail_pane_card_moves_with_the_layout,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
    with (
        c.case("detail_pane_is_a_sheet_on_a_phone"),
        new_page(viewport=_PHONE, has_touch=True, is_mobile=True) as phone,
    ):
        check_detail_pane_is_a_sheet_on_a_phone(load_gallery(phone, static_server))
